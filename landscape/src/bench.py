from photos import *
import math, statistics, os

# Real-time motion and requestAnimationFrame intervals. No synthetic clock.
code = """([mode,seconds,start])=>new Promise((resolve,reject)=>{
 let a,last,miss=0,frames=[],first=null,hidden=0,slow=[];tw.resetPerf?.();const range=tw.config.bounds,w=range[2]-range[0],h=range[3]-range[1];
 function frame(now){
  if(window.loss) return reject(Error('WebGL context lost, measurement invalid'));
  if(document.hidden)hidden++
  if(!a){a=last=now}else{if(now-last>40)slow.push([now-a,now-last,tw.stats().waiting,document.visibilityState,document.hasFocus()]);frames.push(now-last);last=now}
  const t=Math.min(seconds,(now-a)/1000);
  if(mode==='walk'||mode==='air'){
   const v=start.slice(),d=t*(mode==='walk'?1.45:11);v[0]+=d*Math.sin(v[2]*Math.PI/180);v[1]+=d*Math.cos(v[2]*Math.PI/180);tw.pose(v)
  }else{
   const sign=mode==='east'?1:-1,x=Math.max(.001,Math.min(w-.001,(sign===1?0:w)+sign*t*100000/3600)),y=h/2;
   tw.pose([x,y,90*sign,8,-6]);
   for(let m=0;m<=300;m+=1){const px=x+m*sign;if(px>=0&&px<w&&!tw.has(px,y)){miss++;if(!first)first=[t,px,y];break}}
  }
  if(t>=seconds)resolve({frames,miss,first,hidden,slow,state:tw.stats()});else requestAnimationFrame(frame)
 }requestAnimationFrame(frame)
})"""


def memory(cdp):
    procs = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
    rss = 0
    pid = -1
    for p in procs:
        if p["type"] == "GPU":
            pid = p["id"]
        try:
            rss += psutil.Process(p["id"]).memory_info().rss
        except psutil.Error:
            pass
    used = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return dict(
        chromeRSS=round(rss / 1048576, 1), totalGpuMiB=int(used.splitlines()[0]), gpuPID=pid
    )


def run():
    label = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    assert Path(label).name == label and label not in (".", "..")
    report = WORK / (label + ".json")
    rows = []
    with browser(1920, 1080) as (b, page):
        cdp = b.new_browser_cdp_session()
        net = page.context.new_cdp_session(page)
        net.send("Network.clearBrowserCache")
        net.send("Network.setCacheDisabled", {"cacheDisabled": True})
        env = load(page, "?quality=high")
        print(env, flush=True)
        assert env[:2] == [1920, 1080] and "4060 Laptop" in env[2]
        vs = page.evaluate("tw.config.views")
        record = dict(env=env, runs=rows)
        save(report, record)
        for mode, dt, v in [("walk", 20, vs[0]), ("air", 20, vs[10])] + (
            [
                ("east", 180, [0.001, H / 2, 90, 8, -6]),
                ("west", 180, [W - 0.001, H / 2, -90, 8, -6]),
            ]
            * 3
            if "--route" in sys.argv
            else []
        ):
            page.evaluate("v=>tw.go(v)", v)
            page.wait_for_function("tw.stats().waiting===0", timeout=120000)
            page.wait_for_timeout(550)
            m0 = memory(cdp)
            r = page.evaluate(code, [mode, dt, v])
            save(WORK / (label + "-long-" + str(len(rows)) + ".json"), r.pop("slow"))
            fr = r.pop("frames")
            n = len(fr)
            low = sorted(fr, reverse=True)[: math.ceil(n * 0.01)]
            save(WORK / (label + "-intervals-" + str(len(rows)) + ".json"), fr)
            r.update(
                mode=mode,
                seconds=round(sum(fr) / 1000, 3),
                fps=round(1000 / statistics.mean(fr), 2),
                low=round(1000 / statistics.mean(low), 2),
                frames=n,
                start=m0,
                end=memory(cdp),
            )
            assert not r["state"]["errors"] and r["state"]["bad"] == 0 and r["state"]["tris"] > 0
            rows.append(r)
            save(report, record)
            print(r, flush=True)


if __name__ == "__main__":
    run()
