import * as T from 'three'
import { bitmap } from './models'
import { partial, progress } from './progress'
import { hash } from './world'
const shared = new URL('shared/', document.baseURI)
// Vite embeds the build's own vegetation metadata. No second region lookup.
// Detailed tree canopy maps can replace the neutral samples after first draw.
declare const __LOWLAND_FALLBACK__: typeof import('../sample/shared/lowland.json')
export const lowland = __LOWLAND_FALLBACK__
export const regionSize = new T.Vector2()
const canopy = lowland.lowlandVegetation.canopy
function swatch(color: string) {
  const c = document.createElement('canvas')
  c.width = c.height = 32
  const ctx = c.getContext('2d')!
  ctx.fillStyle = color
  ctx.fillRect(0,0,c.width,c.height)
  return new T.CanvasTexture(c)
}
progress(1)
const finish = await bitmap(new URL('finishes.webp', shared).href, true).then(image => {
  const texture = new T.Texture(image)
  texture.needsUpdate = true
  return texture
}).catch(error => {
  partial(error)
  return swatch('#887e74')
})
const crowns = swatch('#52694d'), slopeMap = swatch('#8080ff'), roughness = swatch('#c0c0c0')
export async function loadCanopy() {
  for (const [texture, path] of [[crowns, canopy.color], [slopeMap, canopy.normal], [roughness, canopy.roughness]] as const) {
    try {
      const image = await bitmap(new URL(path, shared).href, true)
      texture.dispose()
      texture.image = image
      texture.needsUpdate = true
      await new Promise(requestAnimationFrame)
    } catch (e) { partial(e) }
  }
}
for (const t of [finish, crowns, slopeMap, roughness]) {
  if (t === finish || t === crowns) t.colorSpace = T.SRGBColorSpace
  t.wrapS = t.wrapT = T.RepeatWrapping
  t.anisotropy = 4
}
function bindCanopy(s: T.WebGLProgramParametersWithUniforms) {
  s.uniforms.canopy = { value: crowns }
  s.uniforms.relief = { value: slopeMap }
  s.uniforms.gloss = { value: roughness }
  s.uniforms.bounds = { value: regionSize }
  s.uniforms.warp = { value: canopy.uvOffsetSines.map((v: number[]) => new T.Vector4().fromArray(v)) }
}
// One world-space canopy projection on both sides of the region boundary. The
// vertical projections take over on steep faces, without stretching the crowns.
const woodland = `uniform vec2 bounds;uniform vec4 warp[${canopy.uvOffsetSines.length}];
uniform sampler2D canopy,relief,gloss;
vec3 grove(vec2 pos){
 vec2 uv=vec2(pos.x,-pos.y);
 for(int i=0;i<${canopy.uvOffsetSines.length};i++)uv+=warp[i].xy*sin(dot(pos,warp[i].zw));
 uv/=vec2(${canopy.tileMeters.join(',')});
 vec3 c=texture2D(canopy,uv).rgb;
 vec3 n=normalize(texture2D(relief,uv).rgb*2.-1.);
 float r=texture2D(gloss,uv).r;
 float light=dot(n,vec3(.61,-.42,.77));
 return c*vec3(.86,.92,1.03)*clamp(.94+2.2*(light-.77)+(.85-r)*1.7,.53,1.34);
}
vec3 woodedSlope(vec3 p){
 vec3 n=abs(normalize(cross(dFdx(p),dFdy(p))));
 vec3 w=pow(n,vec3(3.));w/=max(dot(w,vec3(1.)),.001);
 vec3 c=grove(p.xz);
 if(n.y<.93)c=mix(c,c*w.y+grove(p.xy)*w.z+grove(p.zy)*w.x,1.-smoothstep(.6,.93,n.y));
 return c;
}
`
const atlasCode = `uniform sampler2D finish;
vec3 materialCell(float index,vec2 coord){vec2 origin=vec2(mod(index,4.),3.-floor(index/4.));
 vec2 uv=(origin+clamp(fract(coord),.005,.995))*.25;
 return textureGrad(finish,uv,dFdx(coord)*.25,dFdy(coord)*.25).rgb;}
`
export const hills = new T.MeshLambertMaterial({ vertexColors: true, side: T.DoubleSide })
hills.onBeforeCompile = (s) => {
  bindCanopy(s)
  s.vertexShader =
    'varying vec3 world;\n' +
    s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nworld=position;')
  s.fragmentShader =
    woodland +
    'varying vec3 world;\n' +
    s.fragmentShader.replace(
      '#include <color_fragment>',
      `#include <color_fragment>
   if(world.y>0.)diffuseColor.rgb=woodedSlope(world);`,
    )
}
export const cut = { value: new T.Vector4(0, 0, -1, -1) }
export const night = { value: 0 },
  trust = { value: 0 }
// One local irradiance map for the pavement, walls, street meshes and people.
// R = warm street lighting, G = headlight beams, B = local receiving height.
const side=320
const pixels=new Uint8Array(side*side*4)
const irradiance=new T.DataTexture(pixels,side,side)
irradiance.minFilter=irradiance.magFilter=T.LinearFilter
irradiance.needsUpdate=true
const extent=new T.Vector4(0,0,0,0)
let lastUpdate=-1
export const roadLightCode=`
uniform sampler2D streetMap;
uniform vec4 extent;
uniform float afterDark;
vec3 illumination(vec3 world){
 if(afterDark<.5 || extent.z==0.)return vec3(0.);
 vec2 p=(vec2(world.x,-world.z)-extent.xy)*extent.z;
 float edge=max(abs(p.x),abs(p.y));
 if(edge>=.5)return vec3(0.);
 vec3 light=texture2D(streetMap,p+.5).rgb;
 float above=abs(world.y-extent.w-(light.b-.5)*64.);
 return (1.-smoothstep(.38,.495,edge))*(1.-smoothstep(2.2,5.,above))*
   (vec3(1.,.88,.72)*light.r*1.16+vec3(.97,.97,1.)*light.g*1.36);
}`
export function bindRoadLight(s:T.WebGLProgramParametersWithUniforms){
 s.uniforms.streetMap={value:irradiance};s.uniforms.extent={value:extent};s.uniforms.afterDark=night
}
export function paintLights(clock:number,x:number,y:number,quality:number,ground:(x:number,y:number)=>number,
 lamps:{x:number;y:number}[],cars:{x:number;y:number;u:number;v:number;lift?:number;model:number;car:boolean}[],front:(id:number)=>number){
 if(!night.value){extent.z=0;return}
 const span=[100,152,190][quality],scale=side/span
 if(extent.z===1/span && clock-lastUpdate<1/[12,20,30][quality] && Math.hypot(x-extent.x,y-extent.y)<1)return
 lastUpdate=clock
 extent.set(Math.round(x*scale)/scale,Math.round(y*scale)/scale,1/span,ground(x,y))
 pixels.fill(0)
 function stamp(cx:number,cy:number,heading?:{u:number;v:number;lift?:number},weak=false){
   const radius=heading?10:17
   const px=(cx-extent.x)*scale+side/2,py=(cy-extent.y)*scale+side/2,r=radius*scale
   if(px<-r||px>=side+r||py<-r||py>=side+r)return
   const z=Math.max(0,Math.min(255,128+4*(ground(cx,cy)+(heading?.lift??0)-extent.w)))
   for(let j=Math.max(0,Math.floor(py-r));j<Math.min(side,py+r);j++){
     for(let i=Math.max(0,Math.floor(px-r));i<Math.min(side,px+r);i++){
       const dx=(i+.5-px)/scale,dy=(j+.5-py)/scale,k=4*(j*side+i)
       let w=0
       if(heading){
         const d=dx*heading.u+dy*heading.v+8
         if(d<=0||d>=18)continue
         const lateral=(dx*heading.v-dy*heading.u)/((weak?.9:1.55)+d*.19)
         w=Math.min(1,d*.62)*(1-d/18)**2*Math.max(0,1-lateral*lateral)**2*(weak?.83:1.26)
       }else{
         const q=(dx*dx+dy*dy)/289
         if(q>=1)continue
         w=(1-q)**2/(1+q*3.4)
       }
       if(w<.002)continue
       const channel=heading?k+1:k
       if(255*w>Math.max(pixels[k],pixels[k+1]))pixels[k+2]=z
       pixels[channel]=Math.min(255,pixels[channel]+w*(255-pixels[channel]))
     }
   }
 }
 for(const p of lamps)stamp(p.x,p.y)
 for(const a of cars)if(a.car){
   const reach=front(a.model)+8
   stamp(a.x+a.u*reach,a.y+a.v*reach,a,a.model>=7&&a.model<=9)
 }
 irradiance.needsUpdate=true
}

function atlas() {
  const c = document.createElement('canvas')
  c.width = 256
  c.height = 4096
  const a = c.getContext('2d')!
  a.fillStyle = 'white'
  a.fillRect(0, 0, 256, 4096)
  for (let i = 1; i < 16; i++) {
    a.save()
    a.translate(0, (15 - i) * 256)
    function r(x: number, y: number, w: number, h: number, col: string) {
      a.fillStyle = col
      a.fillRect(x, y, w, h)
    }

    if (i >= 8) {
      // Shared infill modules: sliding balcony doors, paired windows, grille, shop and gate.
      const frame = (x: number, y: number, w: number, h: number, n: number, col: string) => {
        r(x - 6, y - 6, w + 12, h + 12, '#c0c7c4')
        r(x - 3, y - 3, w + 6, h + 6, '#3e4241')
        r(x, y, w, h, col)
        r(x, y, w, h * 0.22, '#809095')
        r(x, y + h * 0.22, w, 4, '#adb6b3')
        for (let k = 1; k < n; k++) r(x + (w * k) / n - 2, y, 4, h, '#a8b3b5')
        r(x - 9, y - 12, w + 18, 7, '#717b79')
      }
      if (i === 8) {
        frame(19, 44, 218, 164, 4, '#43555c')
        r(9, 159, 238, 7, '#414c4d')
        for (let k = 14; k < 251; k += 13) r(k, 165, 3, 55, '#606d6c')
        r(0, 218, 256, 22, '#d5d2c4')
      }
      if (i === 9) {
        frame(26, 60, 70, 103, 2, '#5d7073')
        frame(130, 60, 95, 104, 2, '#475962')
        r(118, 181, 118, 9, '#848878')
      }
      if (i === 10) {
        frame(24, 78, 206, 81, 4, '#56656c')
        r(8, 58, 238, 13, '#627476')
        for (let j = 24; j < 232; j += 10) r(j, 100, 2, 65, '#889493')
        r(20, 149, 216, 4, '#92a1a2')
      }
      if (i === 11) {
        frame(30, 48, 141, 138, 3, '#526369')
        r(185, 122, 62, 49, '#dadad5')
        r(192, 129, 42, 33, '#697479')
        for (let j = 130; j < 164; j += 5) r(192, j, 42, 2, '#909692')
        r(16, 189, 161, 10, '#96958e')
      }
      if (i === 12) {
        frame(18, 48, 220, 209, 4, '#33434a')
        r(28, 181, 200, 5, '#acb9ba')
        r(12, 15, 232, 23, '#416066')
        r(17, 231, 222, 25, '#687175')
      }
      if (i === 13) {
        frame(19, 46, 57, 211, 1, '#4f5960')
        r(90, 44, 150, 212, '#87918b')
        for (let j = 53; j < 255; j += 8) r(90, j, 150, 2, '#656c6a')
        r(10, 24, 236, 15, '#766357')
      }
      if (i === 14 || i === 15) {
        frame(16, 53, 224, 211, 3, '#4a5960')
        for (let j = 16; j < 240; j += 13) r(j, 108, 3, 148, '#89908b')
        r(14, 168, 228, 5, '#9fa5a3')
        r(9, 22, 238, 24, '#6e7673')
      }
    } else if (i === 3) {
      r(13, 32, 230, 224, '#5c605d')
      r(18, 48, 220, 208, '#a09e94')
      for (let j = 50; j < 250; j += 7) r(18, j, 220, 2, '#797a76')
      r(0, 15, 256, 26, '#dbd5c7')
    } else {
      let x = i === 4 ? 10 : i === 7 ? 68 : 44,
        y = i === 2 ? 48 : 60,
        w = 256 - 2 * x,
        h = i === 5 ? 53 : 116
      r(x - 8, y - 9, w + 16, h + 24, '#b7b5ac')
      r(x - 4, y - 5, w + 8, h + 10, '#3e484b')
      const g = a.createLinearGradient(0, y, 0, y + h)
      g.addColorStop(0, '#768997')
      g.addColorStop(0.52, '#51636e')
      g.addColorStop(1, '#334246')
      a.fillStyle = g
      a.fillRect(x, y, w, h)
      for (let j = x; j < x + w; j += w / 3) r(j, y, 4, h, '#c7ceca')
      r(x, y + 27, w, 4, '#c7ceca')
      r(x - 10, y + h + 6, w + 20, 6, '#e4e3dd')
      if (i === 2) {
        for (let j = x; j < x + w; j += 14) r(j, y + 30, 2, h - 30, '#a5a6a2')
        r(x - 9, y + h * 0.64, w + 18, 4, '#aaaaac')
      }
      if (i === 7) {
        r(26, y - 19, 204, 9, '#737e7c')
        r(7, y + h - 28, 54, 40, '#dad7cf')
        r(12, y + h - 24, 38, 33, '#767b7b')
      }
      if (i === 6) {
        r(0, 2, 256, 30, '#c76236')
        r(0, 0, 20, 256, '#bf3c2e')
      }
    }
    a.restore()
  }
  const t = new T.CanvasTexture(c)
  t.colorSpace = T.SRGBColorSpace
  t.anisotropy = 4
  t.wrapS = T.RepeatWrapping
  return t
}
export const facades = new T.MeshLambertMaterial({
  map: atlas(),
  vertexColors: true,
  side: T.DoubleSide,
})
facades.onBeforeCompile = (s) => {
  bindRoadLight(s)
  s.uniforms.finish = { value: finish }
  s.uniforms.uNight = night
  s.uniforms.uTrust = trust
  s.vertexShader =
    'varying vec3 lightSite;attribute float style;attribute float verified;attribute float cladding;varying vec2 vs;varying vec3 masonry;\n' +
    s.vertexShader.replace(
      '#include <uv_vertex>',
      '#include <uv_vertex>\n lightSite=(modelMatrix*vec4(position,1.)).xyz;vs=vec2(style,verified);masonry=vec3(abs(normal.x)>abs(normal.z)?position.z:position.x,cladding>14.5?position.z:position.y,cladding);',
    )
  s.fragmentShader =
    atlasCode +
    roadLightCode + 'varying vec3 lightSite;uniform float uNight,uTrust;varying vec2 vs;varying vec3 masonry;\n' +
    s.fragmentShader
      .replace(
        '#include <map_fragment>',
        `vec2 t=vec2(fract(vMapUv.x),(vs.x+fract(vMapUv.y))/16.);vec4 tex=textureGrad(map,t,dFdx(vMapUv)/vec2(1.,16.),dFdy(vMapUv)/vec2(1.,16.));float variant=fract(sin(dot(floor(vMapUv),vec2(72.22,19.51))+dot(floor(vColor*255.+.5)/255.,vec3(6.3,11.9,8.4))+floor(vs.x+.5)*1.71)*452.1);
   vec2 cell=fract(vMapUv);
   if(vs.x>0.5&&tex.r<.21&&tex.r<tex.b&&abs(vs.x-3.)>.1){
    tex.rgb=mix(tex.rgb,vec3(.63,.56,.4),smoothstep(.58,.96,variant)*step(cell.y,.32+variant*.31));
    tex.rgb+=vec3(.075,.102,.13)*smoothstep(.29,.76,cell.y);
    tex.rgb*=.72+.5*variant;
   }
   if(abs(vs.x-3.)<.1){
    tex.rgb*=.77+.33*variant;
    if(variant>.5&&cell.x>.09&&cell.x<.91&&cell.y<.79){
      tex.rgb=mix(vec3(.035,.066,.076),vec3(.12,.17,.23),cell.y);
      if(abs(cell.x-.5)<.013||abs(cell.y-.59)<.014)tex.rgb=vec3(.38,.4,.39);
      if(cell.y<.16)tex.rgb=vec3(.095,.11,.12);
    }
   }
   if(vs.x>0.)tex.rgb*=.75+.25*smoothstep(.0,.19,1.-cell.y);
   float finishIndex=floor(masonry.z+.5);float scale=(finishIndex==10.?2.0:finishIndex==8.?1.2:1.0);
   vec3 tile=materialCell(finishIndex,masonry.xy/scale);
   vec3 base=tile/(finishIndex==11.?vec3(.40,.36,.29):finishIndex==12.?vec3(.215,.28,.26):finishIndex==13.?vec3(.49,.46,.41):finishIndex==14.?vec3(.14,.24,.33):vec3(.23,.21,.18));
   float isWall=smoothstep(.57,.92,min(min(tex.r,tex.g),tex.b));
   if(vs.x>.5)tex.rgb*=mix(vec3(1.),clamp(mix(base,vec3(dot(base,vec3(.22,.64,.14))),.42),vec3(.44),vec3(1.48)),isWall*.76);
   if(vs.x>.5&&isWall>.5)tex.rgb*=.96+.035*cos(masonry.y*1.74+masonry.x*.62);
   if(vs.x>.5&&vs.x<2.5&&cell.x>.19&&cell.x<.81&&cell.y>.34&&cell.y<.73&&variant>.54){
     vec2 bars=abs(fract(cell*vec2(17.,8.))-.5);float wire=1.-smoothstep(.018,.055,min(bars.x,bars.y));tex.rgb=mix(tex.rgb,vec3(.3,.32,.32),wire*.7);
   }
   if(vs.x<.5&&abs(vNormal.y)<.1&&masonry.z>=8.)tex.rgb*=mix(vec3(1.),clamp(base,vec3(.37),vec3(1.42)),.32);
   // Ground-contact concrete formwork only. The wall's UVs here are metres.
   if(vs.x<-.5){
     vec2 p=vMapUv/vec2(2.1,1.05);
     vec2 joint=abs(fract(p)-.5);
     float detail=1.-smoothstep(.02,.12,length(fwidth(p)));
     float seam=smoothstep(.488,.498,max(joint.x,joint.y));
     float drain=1.-smoothstep(.034,.054,length((fract(p)-vec2(.28,.4))*vec2(2.,1.)));
     float tone=.76+.24*clamp(dot(base,vec3(.23,.62,.15)),.5,1.4);
     tex.rgb=vec3(tone*(1.-detail*(.42*seam+.72*drain)));
   }
   if(finishIndex>14.5){
     float weather=dot(tile,vec3(.25,.55,.2));
     tex.rgb=vec3(.78+clamp(weather*1.8,.05,.49));
     if(vColor.r>vColor.g*1.7||vColor.b>vColor.r*1.65)tex.rgb*=.91+.09*cos(masonry.x*32.);
   }
   diffuseColor*=tex;`,
      )
      .replace(
        '#include <emissivemap_fragment>',
        `if(uNight>0.){
 totalEmissiveRadiance+=diffuseColor.rgb*illumination(lightSite)*.62;
 if(vs.x>.5&&tex.r<.34&&tex.b>tex.r){
   float pane=floor(cell.x*3.);
   float room=fract(variant*13.79+floor(vMapUv.y)*.353+floor(vMapUv.x)*.431);
   float shade=fract(variant*3.2+pane*.372);
   vec3 temp=mix(vec3(1.,.54,.24),vec3(.83,.92,1.),fract(room*4.33));
   float openRoom=smoothstep(.39,.5,room)*(.18+1.14*fract(room*7.18));
   totalEmissiveRadiance+=temp*openRoom*(.45+.55*shade)*(.6+.4*cell.y);
 }
}
 if(uTrust>.5)diffuseColor.rgb=mix(vec3(.96,.31,.065),vec3(.04,.64,.79),vs.y);`,
      )
}
export const plain = new T.MeshLambertMaterial({ vertexColors: true, side: T.DoubleSide })
plain.onBeforeCompile=s=>{
 bindRoadLight(s)
 s.vertexShader='varying vec3 lightSite;\n'+s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nlightSite=(modelMatrix*vec4(position,1.)).xyz;')
 s.fragmentShader=roadLightCode+'varying vec3 lightSite;\n'+s.fragmentShader.replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\ntotalEmissiveRadiance+=diffuseColor.rgb*illumination(lightSite);')
}
// World-space grit on the floor and vertical formwork seams on the walls.
// Track vertices have lining=0. Depth and the light spacing are inferred.
export const subway = plain.clone()
subway.onBeforeCompile=(s,renderer)=>{
 plain.onBeforeCompile(s,renderer)
 s.uniforms.concreteNoise={value:noise}
 s.vertexShader='attribute float lining;varying float section;\n'+s.vertexShader.replace(
   '#include <begin_vertex>','#include <begin_vertex>\nsection=lining;')
 s.fragmentShader='varying float section; uniform sampler2D concreteNoise;\n'+s.fragmentShader.replace(
   '#include <color_fragment>',`#include <color_fragment>
   if(section>.5){
     vec2 uv=section>1.5 ? lightSite.xz : vec2(dot(lightSite.xz,vec2(.84,.54)),lightSite.y);
     float dirt=texture2D(concreteNoise,uv*.004).r;
     float spot=texture2D(concreteNoise,uv*.087).r;
     float seam=1.-smoothstep(.006,.016+fwidth(uv.x)*.12,abs(fract(uv.x/3.2)-.5));
     float joint=1.-smoothstep(.004,.014+fwidth(uv.y)*.17,abs(fract(uv.y/1.45)-.5));
     float wet=texture2D(concreteNoise,uv*vec2(.012,.0008)).r;
     diffuseColor.rgb*=(.78+.22*dirt+.15*spot)*(1.-.21*seam-.09*joint);
     if(section<1.5)diffuseColor.rgb*=.82+.21*wet;
   }`).replace('#include <emissivemap_fragment>',`#include <emissivemap_fragment>
     if(section>2.5)totalEmissiveRadiance+=vec3(1.,.92,.7);
     else if(section>.5)totalEmissiveRadiance+=diffuseColor.rgb*vec3(.55,.50,.40)*(.74+.26*cos(dot(lightSite.xz,vec2(.51,.4))));`)
}
const pix = new Uint8Array(512 * 512)
for (let y = 0; y < 512; y++) for (let x = 0; x < 512; x++) pix[x + 512 * y] = hash(x, y) * 255
const noise = new T.DataTexture(pix, 512, 512, T.RedFormat)
noise.wrapS = noise.wrapT = T.RepeatWrapping
noise.magFilter = T.LinearFilter
noise.minFilter = T.LinearMipMapLinearFilter
noise.generateMipmaps = true
noise.needsUpdate = true
// The 4x4 sheet has no gutter. At grazing angles an anisotropic footprint
// crosses into the next cell (including its mipmaps) even with inset UVs.
// Keep the facade atlas untouched. The eight ground materials each get an
// independent wrapping layer and mip chain, without rescaling the source.
function groundLayers() {
  const size = finish.image.width / 4,
    stride = size * size * 4
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = size
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!
  const data = new Uint8Array(8 * stride)
  for (let layer = 0; layer < 8; layer++) {
    ctx.drawImage(
      finish.image,
      (layer % 4) * size,
      // The bitmap was flipped at decode time for WebGL. Reverse atlas rows
      // here, keeping the pixels within each ground layer in GL order.
      (3 - Math.floor(layer / 4)) * size,
      size,
      size,
      0,
      0,
      size,
      size,
    )
    const rgba = ctx.getImageData(0, 0, size, size).data
    data.set(rgba, layer * stride)
  }
  const t = new T.DataArrayTexture(data, size, size, 8)
  t.colorSpace = T.SRGBColorSpace
  t.wrapS = t.wrapT = T.RepeatWrapping
  t.magFilter = T.LinearFilter
  t.minFilter = T.LinearMipmapLinearFilter
  t.generateMipmaps = true
  t.anisotropy = finish.anisotropy
  t.needsUpdate = true
  return t
}
const paving = groundLayers()
const groundCode = `uniform highp sampler2DArray paving;
vec3 materialCell(float index,vec2 coord){
 return textureGrad(paving,vec3(coord,index),dFdx(coord),dFdy(coord)).rgb;
}
`
// Field boundaries and planted rows use metre coordinates, continuous across
// tile edges. Stagger neighbouring strips to avoid a north-aligned pixel grid.
const fieldCode = `
vec3 fieldColour(vec2 gp, float stain){
 vec2 p=mat2(.932,.362,-.362,.932)*gp;
 p.x+=2.6*sin(p.y*.012);p.y+=1.8*sin(p.x*.018);
 float row=floor(p.y/33.);
 float width=38.+19.*fract(sin(row*4.29)*73.19);
 vec2 parcel=vec2((p.x+row*17.3)/width,p.y/33.);
 vec2 edge=abs(fract(parcel+.5)-.5)*vec2(width,33.);
 float seed=fract(sin(dot(floor(parcel),vec2(6.71,18.09)))*917.4);
 float u=seed>.55?p.x:p.y;
 float ridge=abs(fract(u*1.24)-.5);
 float detail=1.-smoothstep(.09,.55,fwidth(u));
 vec3 crop=mix(vec3(.103,.182,.042),vec3(.34,.32,.095),seed);
 crop*=1.+stain*.22+detail*.19*cos(ridge*6.283);
 float bank=min(edge.x,edge.y);
 vec3 earth=mix(vec3(.14,.091,.037),vec3(.31,.26,.092),1.-smoothstep(.12,.26,bank));
 return mix(crop,earth,(1.-smoothstep(.32,.54,bank))*(1.-smoothstep(.4,2.3,length(fwidth(p)))));
}
`
export function surface(t: T.Texture, asphaltMask: T.Texture) {
  const mat = new T.MeshLambertMaterial({ map: t })
  mat.onBeforeCompile = (s) => {
    bindRoadLight(s)
    s.uniforms.paving = { value: paving }
    bindCanopy(s)
    s.uniforms.asphaltMask = { value: asphaltMask }
    s.uniforms.cut = cut
    s.uniforms.grain = { value: noise }
    s.vertexShader =
      'varying vec3 site;varying vec2 gp;varying float incline;\n' +
      s.vertexShader.replace(
        '#include <begin_vertex>',
        '#include <begin_vertex>\nincline=normal.y;site=(modelMatrix*vec4(position,1.)).xyz;gp=site.xz;',
      )
    s.fragmentShader =
      woodland +
      roadLightCode + groundCode +
      fieldCode +
      'varying vec3 site;varying vec2 gp;varying float incline;uniform vec4 cut;uniform sampler2D grain,asphaltMask;\n' +
      s.fragmentShader.replace(
        '#include <map_fragment>',
        `
   if(gp.x>=cut.x && gp.x<=cut.z && -gp.y>=cut.y && -gp.y<=cut.w)discard;
   if(textureLod(map,vMapUv,0.).a<.5) discard;
   vec3 tag=texture2D(map,vMapUv).rgb;float stain=texture2D(grain,gp*.0019).r-.5;
   float speck=texture2D(grain,gp*.016).r-.5;float haze=texture2D(grain,gp*.00029).r-.5;
   vec3 result=tag;float dist=length(vViewPosition);vec2 p=gp+vec2(.18*stain,.12*stain);
   float distanceMask=texture2D(asphaltMask,vMapUv).r;
   float aa=clamp(fwidth(distanceMask)*.53,.012,.28);
   if(tag.g>.56&&tag.b<.06){result=fieldColour(gp,stain);}
   else if(tag.r>.62&&tag.g>.26&&tag.b<.06){
     float u=gp.x*.93+gp.y*.27;
     float beds=smoothstep(.12,.24,abs(fract(u/1.34)-.5));
     result=mix(materialCell(4.,p/2.5)*1.65,materialCell(3.,p/1.55)*1.62,beds*(.7+speck*.33));
    }else if(tag.b>tag.g*1.08&&tag.b>tag.r*1.02){
      vec3 aggregate=materialCell(5.,p/2.5)*1.38*vec3(1.18,1.07,.91);
      vec3 tar=materialCell(0.,gp/3.4)*2.36+vec3(.012,.011,.009);
      vec2 slabs=gp/vec2(3.15,4.64);
      vec2 edge=abs(fract(slabs)-.5);
      float seam=smoothstep(.493,.499,max(edge.x,edge.y))*(1.-smoothstep(.02,.13,length(fwidth(slabs))));
      vec3 apron=materialCell(1.,gp/3.8)*1.43*(1.-.4*seam+.24*haze);
      float marks=texture2D(grain,gp*.00088).r;
      result=mix(tar,aggregate,smoothstep(.105,.189,tag.b));
      result=mix(result,apron,smoothstep(.224,.32,tag.b));
      result*=.91+.24*marks-.22*smoothstep(.68,.84,marks+stain*.23);
   }else if(tag.r>.38&&tag.g<.17&&tag.b<.15){result=materialCell(2.,gp/1.15)*1.57;
   }else if(tag.r>.26&&abs(tag.r-tag.g)<.135&&tag.b>.22){
     float flag=tag.r>.565?1.:0.;vec2 dims=mix(vec2(1.32,1.5),vec2(.5,.5),flag);
     vec2 edge=abs(fract(gp/dims)-.5);vec2 footprint=fwidth(gp/dims);
     float seam=smoothstep(.477,.498,max(edge.x,edge.y))*(1.-smoothstep(.03,.23,length(footprint)));
     vec3 slab=materialCell(1.,gp/3.3)*1.51;
     slab=mix(slab,vec3(.29,.286,.274),.44);
     result=(flag>.5?materialCell(6.,gp/2.35)*1.82:slab)*(1.-.35*seam);
     result*=.93+.16*texture2D(grain,(floor(gp/dims)+.5)/512.).r;
   }else if(tag.g>tag.r*1.25&&tag.b>tag.r*1.15){
     vec3 water=vec3(.067,.103,.094)+vec3(.09)*pow(texture2D(grain,gp*vec2(.005,.04)).r,7.);
     result=mix(vec3(.21,.22,.135)*(1.+stain*.7),water,smoothstep(.982,.999,incline));
   }else if(tag.g>tag.r*1.12&&tag.g>tag.b*1.36){
     vec3 grass=materialCell(3.,p/4.);vec3 soil=materialCell(4.,p/2.5);
     result=mix(soil,grass*vec3(1.23,1.45,1.25),smoothstep(-.49,-.06,stain+speck*.26))*(1.24+haze*.45);
     result=mix(result,tag*(.85+.35*grass.g),smoothstep(.30,.48,tag.g)*.74);
     if(tag.g<.15){
       vec2 rim=min(vec2(gp.x,-gp.y),bounds-vec2(gp.x,-gp.y));
       float edge=1.-smoothstep(0.,95.,min(rim.x,rim.y));
       float steep=smoothstep(.66,${Math.sin((canopy.overheadDegrees * Math.PI) / 180).toFixed(5)},(cameraPosition.y-site.y)/max(dist,.01));
       float start=mix(${Number(canopy.suggestedStartMeters).toFixed(1)},25.,max(edge,steep));
       float end=mix(${Number(canopy.impostorEndMeters).toFixed(1)}*.83,89.,max(edge,steep));
       result=mix(result*.72,woodedSlope(site),smoothstep(start,end,dist));
     }
   }else if(tag.r>.23&&tag.r>tag.g*1.3){
      result=materialCell(4.,p/2.07)*1.72;
      result=mix(result,materialCell(3.,p/2.4)*1.37,smoothstep(.04,.37,haze+stain*.7));
   }
   else if(tag.g>tag.b*1.5){result=tag*(.81+materialCell(3.,p/3.).g*1.3+.29*stain+.19*haze);}
   else{result*=.95+.29*stain+.15*speck;}
   if(tag.b>.56 && tag.r>.28 && tag.g>.25){
     vec2 joints=abs(fract(gp/vec2(3.8,5.4))-.5);
     float seam=smoothstep(.494,.499,max(joints.x,joints.y));
     result=mix(vec3(.286,.284,.268),materialCell(1.,gp/4.)*1.38,.32)*(1.-.13*seam);
   }
   if(distanceMask>.06){
    vec3 asphalt=materialCell(0.,gp/4.04);vec3 repair=materialCell(7.,gp/5.3);
    vec3 tar=mix(asphalt,repair,smoothstep(.06,.24,haze)*.53)*1.65;
    float shoulder=smoothstep(.35-aa,.35+aa,distanceMask);
    result=mix(result,vec3(.16,.15,.135)*(1.+.32*speck),shoulder);
    result=mix(result,tar,smoothstep(.502-aa,.502+aa,distanceMask));
   }
   diffuseColor.rgb=result*(1.+.12*speck+.19*stain+.16*haze);
   `,
      ).replace('#include <emissivemap_fragment>', 'totalEmissiveRadiance+=(diffuseColor.rgb+vec3(.032))*illumination(site);')
  }
  return mat
}
export const atmosphere = new T.ShaderMaterial({
  side: T.BackSide,
  depthWrite: false,
  uniforms: {
    sun: { value: new T.Vector3() },
    top: { value: new T.Color() },
    bottom: { value: new T.Color() },
    grain: { value: noise },
    day: { value: 1 },
  },
  vertexShader: `varying vec3 dir;void main(){dir=position;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
  fragmentShader: `
 varying vec3 dir;uniform vec3 sun,top,bottom;uniform sampler2D grain;uniform float day;
 void main(){vec3 d=normalize(dir);float k=max(0.,dot(sun,d));float a=max(d.y,0.);vec3 c=mix(bottom,top,pow(a,.48));
 vec2 uv=d.xz/(.07+a)*.006;float n=texture2D(grain,uv).r*.54+texture2D(grain,uv*2.3).r*.26+texture2D(grain,uv*4.6).r*.14+texture2D(grain,uv*9.1).r*.06;
 c=mix(c,mix(bottom,vec3(1.55),day),smoothstep(.52,.75,n)*smoothstep(.01,.22,a)*.8);
 c+=vec3(1.,.77,.4)*(pow(k,23.)*.37+pow(k,900.)*2.+smoothstep(.99988,.99996,k)*18.)*day;
 gl_FragColor=vec4(c,1.);
 #include <tonemapping_fragment>
 #include <colorspace_fragment>
 }`,
})
