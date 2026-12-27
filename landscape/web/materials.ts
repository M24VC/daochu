import * as T from 'three'
import { hash } from './world'
export const cut = { value: new T.Vector4(0, 0, -1, -1) }
export const night = { value: 0 },
  trust = { value: 0 }
function atlas() {
  const c = document.createElement('canvas')
  c.width = 256
  c.height = 2048
  const a = c.getContext('2d')!
  a.fillStyle = 'white'
  a.fillRect(0, 0, 256, 2048)
  for (let i = 1; i < 8; i++) {
    a.save()
    a.translate(0, (7 - i) * 256)
    function r(x: number, y: number, w: number, h: number, col: string) {
      a.fillStyle = col
      a.fillRect(x, y, w, h)
    }
    for (let y = 0; y < 256; y += i === 5 ? 8 : 18) r(0, y, 256, 1, '#e7e5df')
    if (i === 3) {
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
  s.uniforms.uNight = night
  s.uniforms.uTrust = trust
  s.vertexShader =
    'attribute float style;attribute float verified;varying vec2 vs;\n' +
    s.vertexShader.replace('#include <uv_vertex>', '#include <uv_vertex>\n vs=vec2(style,verified);')
  s.fragmentShader =
    'uniform float uNight,uTrust;varying vec2 vs;\n' +
    s.fragmentShader
      .replace(
        '#include <map_fragment>',
        `vec2 t=vec2(fract(vMapUv.x),(vs.x+fract(vMapUv.y))/8.);vec4 tex=textureGrad(map,t,dFdx(vMapUv)/vec2(1.,8.),dFdy(vMapUv)/vec2(1.,8.));float variant=fract(sin(dot(floor(vMapUv),vec2(72.22,19.51))+dot(floor(vColor*255.+.5)/255.,vec3(6.3,11.9,8.4))+floor(vs.x+.5)*1.71)*452.1);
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
   diffuseColor*=tex;`,
      )
      .replace(
        '#include <emissivemap_fragment>',
        `if(uNight>0.&&vs.x>0.&&tex.r<0.32&&tex.b>tex.r&&fract(sin(dot(floor(vMapUv),vec2(75.,92.))+vColor.r*33.)*416.03)>.43)totalEmissiveRadiance=vec3(1.3,.75,.23)*uNight;
 if(uTrust>.5)diffuseColor.rgb=mix(vec3(.96,.31,.065),vec3(.04,.64,.79),vs.y);`,
      )
}
export const plain = new T.MeshLambertMaterial({ vertexColors: true, side: T.DoubleSide })
const pix = new Uint8Array(512 * 512)
for (let y = 0; y < 512; y++) for (let x = 0; x < 512; x++) pix[x + 512 * y] = hash(x, y) * 255
const noise = new T.DataTexture(pix, 512, 512, T.RedFormat)
noise.wrapS = noise.wrapT = T.RepeatWrapping
noise.magFilter = T.LinearFilter
noise.minFilter = T.LinearMipMapLinearFilter
noise.generateMipmaps = true
noise.needsUpdate = true
export function surface(t: T.Texture) {
  const mat = new T.MeshLambertMaterial({ map: t })
  mat.onBeforeCompile = (s) => {
    s.uniforms.cut = cut
    s.uniforms.grain = { value: noise }
    s.vertexShader =
      'varying vec2 gp;varying float incline;\n' +
      s.vertexShader.replace(
        '#include <begin_vertex>',
        '#include <begin_vertex>\nincline=normal.y;gp=(modelMatrix*vec4(position,1.)).xz;',
      )
    s.fragmentShader =
      'varying vec2 gp;varying float incline;uniform vec4 cut;uniform sampler2D grain;\n' +
      s.fragmentShader.replace(
        '#include <map_fragment>',
        `#include <map_fragment>
   if(gp.x>=cut.x && gp.x<=cut.z && -gp.y>=cut.y && -gp.y<=cut.w)discard;
   float f=texture2D(grain,gp/31.).r-.5;float a=texture2D(grain,gp/534.).r-.5;float g=texture2D(grain,gp/4250.).r-.5;
   diffuseColor.rgb*=1.+f*.34+a*.21+g*.2;
   float grass=step(diffuseColor.r*1.3,diffuseColor.g);
   diffuseColor.rgb*=1.+grass*(.42*a+.36*g);
   if(diffuseColor.g>.23&&diffuseColor.r>diffuseColor.g){
    vec2 slab=abs(fract(gp/vec2(2.8,3.2))-.5);float joint=smoothstep(.489,.499,max(slab.x,slab.y));
    float fade=1.-smoothstep(.01,.19,length(fwidth(gp)));
    diffuseColor.rgb*=1.-.15*joint*fade+.17*texture2D(grain,gp/195.).r-.1;
   }
   if(diffuseColor.b>diffuseColor.r*1.45&&diffuseColor.g>diffuseColor.r*1.5){
    vec3 water=mix(diffuseColor.rgb,vec3(.11,.265,.29),.6)+vec3(.12)*pow(max(0.,texture2D(grain,gp*vec2(.007,.04)).r),9.);
    diffuseColor.rgb=mix(vec3(.225,.245,.129)*(1.+a*.55+f*.28),water,smoothstep(.982,.999,incline));
   }`,
      )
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
