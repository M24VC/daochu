import * as T from 'three'
import { aspect } from './network'
import { model, slot } from './models'
import type { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'

export const phaseClock = { seconds: 0 }
type Asset = {id:string; attachmentsM:Record<string,number[]>; signFaces:{material:string;uvRect:number[]}[]; switchDistancesMeters:number[]; lods:{path:string}[]}
type Library = {models:Asset[]; atlas:{digits:number[][]}; lighting:{colors:Record<string,string>}}
type Part = {g:T.BufferGeometry; material:T.Material; channel:string; digits?:T.BufferGeometry[]}
type Instance = Part & {row:number[]; lod:number; matrix:T.Matrix4}
const dark = new T.Color(0x272727)
const lineMaterial=new T.MeshBasicMaterial({color:0x342f2a,side:T.DoubleSide})
const joint=(x:number,y:number,z:number)=>`${Math.round(x*1000)}:${Math.round(y*1000)}:${Math.round(z*1000)}`

export class Roadside {
  // A seam can split a pair of poles. Only show the conductor when both
  // loaded tile batches actually display its two matching crossarm anchors.
  private supports = new Set<string>()
  private models = new Map<number,Part[][]>()
  private library!: Library
  private prints = new Map<string,T.BufferGeometry>()
  private lettering = new T.MeshLambertMaterial({side:T.DoubleSide})
  private words!: Record<string,Record<string,number[]>>
  private panel(part:Part,row:number[]) {
    const [id,x,y]=row, g=part.g
    const m=this.library.models[id], word=Math.floor((x*11+y*13)%10)
    const key=g.uuid+'-'+word
    if (!this.prints.has(key)) {
      const src=m.signFaces.find(f=>f.material===part.channel)!.uvRect
      const rects=this.words[m.id.endsWith('roof')?'wide':'blade']
      const [u,v,r,b]=Object.values(rects)[word], copy=g.clone(), uv=copy.attributes.uv
      for(let i=0;i<uv.count;i++) uv.setXY(i,u+(uv.getX(i)-src[0])*(r-u)/(src[2]-src[0]),
        v+(uv.getY(i)-src[1])*(b-v)/(src[3]-src[1]))
      this.prints.set(key,copy)
    }
    return {...part,material:this.lettering,g:this.prints.get(key)!}
  }
  private colors = new Map<string,T.Color>()
  ready = false
  async open(glb:GLTFLoader, lib:Library,words:Record<string,Record<string,number[]>>) {
    this.words=words
    const url=new URL('shared/street_signs.webp',document.baseURI).href
    const handler=glb.manager.getHandler(url)
    if(handler) try {
      const map=await handler.loadAsync(url) as T.Texture
      map.flipY=false;map.colorSpace=T.SRGBColorSpace
      this.lettering.map=map
    } catch(error) {console.warn('Sign atlas unavailable',error)}
    this.library = lib
    const surfaces = new Map<string,T.Material>()
    const bundles = new Map<string,Map<string,[number,number]>>()
    for (const [id,m] of lib.models.entries()) {
      this.models.set(id,[[],[],[]])
      for (const [lod,{path}] of m.lods.entries()) {
        if (!bundles.has(path)) bundles.set(path,new Map())
        bundles.get(path)!.set(m.id,[id,lod])
      }
    }
    for (const [name,value] of Object.entries(lib.lighting.colors)) this.colors.set(name,new T.Color(value))
    const paths=[...bundles.keys()]
    const read = async () => {
      while (paths.length) {
        const path=paths.shift()!
        try {
          await slot()
          const {scene}=await model(glb,path)
          for (const node of scene.children) {
            const [id,lod]=bundles.get(path)!.get(node.name)!
            node.traverse(o=>{
              if (!(o instanceof T.Mesh)) return
              const original:T.MeshStandardMaterial=o.material, channel=original.name
              const active=this.colors.has(channel), digit=/_(tens|units)$/.test(channel)
              const key=active ? (original.alphaTest?'icon':'light') : /_face$/.test(channel)?'face':'shell'
              if (!surfaces.has(key)) surfaces.set(key,active ?
                new T.MeshBasicMaterial({map:original.map,alphaTest:original.alphaTest,side:T.DoubleSide,toneMapped:false}) :
                new T.MeshLambertMaterial({map:original.map,side:T.DoubleSide,vertexColors:true}))
              const g:T.BufferGeometry=o.geometry, material=surfaces.get(key)!
              const digits=digit ? lib.atlas.digits.map(([u,v,r,b])=>{
                const copy=g.clone(), uv=copy.attributes.uv
                for (const [i,[x,y]] of [[u,b],[r,b],[r,v],[u,v]].entries()) uv.setXY(i,x,y)
                return copy
              }) : undefined
              this.models.get(id)![lod].push({g,material,channel,digits})
            })
          }
        } catch (error) { console.warn('Roadside bundle unavailable',path,error) }
      }
    }
    await Promise.all([read(),read()])
    this.ready=true
  }
  install(group:T.Group, origin:T.Vector3, rows:number[][], spans:number[][][], hidden:(x:number,y:number)=>boolean) {
    const terminals:{keys:string[];position:T.Vector3}[]=[]
    const draws=new Map<T.Material,Instance[]>(), batches:T.BatchedMesh[]=[]
    const refresh:((p:T.Vector3)=>void)[]=[], signals:((clock:number)=>void)[]=[]
    for (const row of this.ready ? rows : []) {
      const [id,x,y,z,yaw]=row, levels=this.models.get(id)
      if (!levels || hidden(origin.x+x,y-origin.z)) continue
      const matrix=new T.Matrix4().makeRotationY(yaw).setPosition(x,z,-y)
      const fallback=levels.find(parts=>parts.length)
      const pins=this.library.models[id].attachmentsM
      if (fallback && pins.crossarm_1_1) {
        const keys=[1,2,4].map(k=>{
          const p=new T.Vector3().fromArray(pins[`crossarm_1_${k}`]).applyMatrix4(matrix).add(origin)
          return joint(p.x,-p.z,p.y)
        })
        terminals.push({keys,position:new T.Vector3(x,z,-y).add(origin)})
      }
      for (let lod=0;lod<3;lod++) for (const source of levels[lod].length?levels[lod]:fallback??[]) {
        const part=this.lettering.map && source.channel.endsWith('_face') && !row[5] ? this.panel(source,row) : source
        if (!draws.has(part.material)) draws.set(part.material,[])
        draws.get(part.material)!.push({...part,lod,row,matrix})
      }
    }
    for (const [material,list] of draws) {
      const geometries=[...new Set(list.flatMap(o=>o.digits??[o.g]))]
      const batch=new T.BatchedMesh(list.length,
        geometries.reduce((n,g)=>n+g.attributes.position.count,0),
        geometries.reduce((n,g)=>n+g.index!.count,0),material)
      batch.sortObjects=false
      batch.frustumCulled=false
      batch.castShadow=material instanceof T.MeshLambertMaterial
      batch.receiveShadow=batch.castShadow
      const ids=new Map(geometries.map(g=>[g,batch.addGeometry(g)]))
      for (const {g,matrix,channel,row,digits} of list) {
        const id=batch.addInstance(ids.get(digits?.[0]??g)!)
        batch.setMatrixAt(id,matrix)
        const color=this.colors.get(channel)
        if (!color) continue
        const offset=row[6], dir=row[7]
        let previous=-1
        signals.push(clock=>{
          const light=aspect({x:0,y:0,reach:0,angle:0,offset},dir,clock)
          const phase=(clock+offset+dir*19)%38
          if (digits) {
            const left=Math.ceil(phase<15 ? 15-phase : 38-phase)
            const n=channel.endsWith('tens') ? Math.floor(left/10) : left%10
            if (n!==previous) {
              batch.setGeometryIdAt(id,ids.get(digits[n])!)
              batch.setColorAt(id,color);previous=n
            }
          } else if (light!==previous) {
            const active=channel.endsWith('_walk') ? light===2 : channel.endsWith('_stop') ? light!==2 :
              channel===['roadside_red','roadside_amber','roadside_green'][light]
            batch.setColorAt(id,active?color:dark);previous=light
          }
        })
      }
      group.add(batch);batches.push(batch)
      refresh.push(p=>{
        for (let j=0;j<list.length;j++) {
          const {row:[id,x,y,z],lod}=list[j], [near,far]=this.library.models[id].switchDistancesMeters
          const distance=Math.hypot(origin.x+x-p.x,origin.z-y-p.z,z-p.y)
          batch.setVisibleAt(j,distance<310 && lod===(distance<near?0:distance<far?1:2))
        }
      })
    }
    const wire=new T.BufferGeometry(), vertices:number[]=[], indices:number[]=[]
    const connectors=spans.map(([a,b])=>{
      const sag=Math.min(1.1,Math.hypot(a[0]-b[0],a[1]-b[1])*.02)
      for (let i=0;i<=12;i++) {
        const t=i/12, base=vertices.length/3
        const x=a[0]+t*(b[0]-a[0])-origin.x, y=a[1]+t*(b[1]-a[1])+origin.z
        const z=a[2]+t*(b[2]-a[2])-4*t*(1-t)*sag
        vertices.push(x,z-.016,-y,x,z+.016,-y)
        if (i) indices.push(base-2,base,base+1,base-2,base+1,base-1)
      }
      return [joint(a[0],a[1],a[2]),joint(b[0],b[1],b[2])]
    })
    const active=new Uint32Array(indices.length)
    if (spans.length) {
      wire.setAttribute('position',new T.Float32BufferAttribute(vertices,3))
      wire.setIndex(new T.BufferAttribute(active,1));wire.setDrawRange(0,0)
      group.add(new T.Mesh(wire,lineMaterial))
    }
    let previous=-1
    return {
      refresh:(p:T.Vector3)=>{
        refresh.forEach(fn=>fn(p))
        for (const {keys,position} of terminals) for(const k of keys) {
          if (position.distanceToSquared(p)<310**2) this.supports.add(k)
          else this.supports.delete(k)
        }
      },
      tick:()=>{
        signals.forEach(fn=>fn(phaseClock.seconds))
        let n=0, changed=false
        for (let i=0;i<connectors.length;i++) {
          const [a,b]=connectors[i]
          if (!this.supports.has(a) || !this.supports.has(b)) continue
          if (active[n]!==indices[72*i] || previous<0) {
            active.set(indices.slice(72*i,72*i+72),n);changed=true
          }
          n+=72
        }
        if (changed) wire.index!.needsUpdate=true
        if (n!==previous) wire.setDrawRange(0,n)
        previous=n
      },
      dispose:()=>{
        for (const t of terminals) for (const k of t.keys) this.supports.delete(k)
        batches.forEach(b=>b.dispose());wire.dispose()
      },
    }
  }
}
