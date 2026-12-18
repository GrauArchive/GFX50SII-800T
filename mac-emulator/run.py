"""Replay a short scripted session on a local, virtual GFX50S II. No physical card."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from images import HERE, DAT_HASH, RAM_HASH, ZIP_HASH, prepare, local, sha, need

SCENES = ('language', 'live', 'menu', 'film', 'halo')


def buttons(keys, start, step=1060):
    events = []
    for i,key in enumerate(keys):
        t = start + i * step
        if key == '.':
            continue
        if key == 'o':
            events.extend([dict(at_ms=t,adc=dict(channel=3,sample=2800)),
                           dict(at_ms=t+125,adc=dict(channel=3,sample=4000))])
        elif key in 'bqs':
            port,pin = {'b':(9,5), 'q':(6,1), 's':(0,0)}[key]
            events.extend([dict(at_ms=t,gpio=dict(port=port,pin=pin,high=False)),
                           dict(at_ms=t+(350 if key=='s' else 140),gpio=dict(port=port,pin=pin,high=True))])
        else:
            value = dict(u=2074,d=2823,l=3380,r=1568)[key]
            events.extend([dict(at_ms=t,adc=dict(channel=9,sample=value)),
                           dict(at_ms=t+25,gpio=dict(port=7,pin=9,high=False)),
                           dict(at_ms=t+175,gpio=dict(port=7,pin=9,high=True)),
                           dict(at_ms=t+200,adc=dict(channel=9,sample=4000))])
    return events


def timeline(scene, extra):
    need(len(extra)<=48 and set(extra)<=set('udlrobsq.'),'Use up to 48 keys from udlrobsq.')
    actions = []
    end = 12000
    if scene!='language':
        actions += buttons('uuuo.bb.o',12700)
        end = 23340
    if scene in ('menu','film','halo'):
        actions += buttons('..s..o',24040)
        end = 31500
    if scene in ('film','halo'):
        seq='dddr.uuuu..'
        if scene=='halo':
            seq+='o....lddr..'+'d'*14+'..r..'
        actions += buttons(seq,32200,1250)
        end=33700+len(seq)*1250
    if extra:
        actions += buttons(extra,end+700,1250)
        end+=2000+len(extra)*1250
    return actions, end


def check_build(build):
    spec=json.loads((HERE/'pin.json').read_bytes())
    meta=json.loads((build/'build.json').read_bytes())
    exe=build/'fujimod-emulator'
    need(meta['commit']==spec['commit'] and meta['patch']==spec['patch_sha256']
         and meta['executable']==sha(exe.read_bytes()),'Build does not match its receipt or the project pin.')
    return exe,meta


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dat',type=Path,required=True,help='Local, exact GFX50S II 2.12 GXUP0005.DAT')
    p.add_argument('--r23',type=Path,help='Optional exact R23 RC1 ZIP, generated locally')
    p.add_argument('--build',type=Path,default=HERE/'build')
    p.add_argument('--out',type=Path,required=True,help='New local output folder')
    p.add_argument('--scene',choices=SCENES,default='menu')
    p.add_argument('--keys',default='',help='Optional extra keys e.g. dddr.  See README.')
    p.add_argument('--keep',action='store_true',help='Keep a PRIVATE full memory snapshot in the output')
    args=p.parse_args()
    need(args.r23 or args.scene not in ('film','halo'),'This scene needs --r23')
    actions,ms=timeline(args.scene,args.keys)
    build=local(args.build)
    exe,receipt=check_build(build)
    out=local(args.out)
    need(not out.exists(),'--out must be a new folder')
    out.mkdir(mode=0o700,parents=True)
    env={k:v for k,v in os.environ.items() if not k.startswith(('GFX','XT5','FUJIMOD_'))}
    env['FUJIMOD_HANDOVER_CACHE']='0'
    with TemporaryDirectory(dir=out,prefix='private-') as tmp:
        d=Path(tmp)
        hashes=prepare(args.dat,args.r23,build/'src',d)
        print('Verified',len(hashes),'preloads. Simulating',ms/1000,'guest seconds.',flush=True)
        args_cli=[exe,'boot','--camera',d/'camera.json','--cpu-backend','dynarmic',
                  '--seconds',str(ms/1000),'--wall-seconds','420','--screenshot',d/'screen.png']
        if actions:
            args_cli+=['--actions',json.dumps(actions,separators=(',',':'))]
        if args.keep:
            args_cli+=['--save-snapshot',d/'private.snap']
        with (d/'trace.json').open('wb') as f:
            subprocess.run(args_cli,cwd=d,env=env,stdout=f,check=True,timeout=480)
        run=json.loads((d/'trace.json').read_bytes())
        steps=run['instructions']
        need(run['cpu_backend']=='dynarmic' and len(steps)==4 and min(steps)>0,'Incomplete XP4 session')
        need(not run['state']['failure'] and not run['discovery_callee_stubs'],'Stopped or stubbed guest')
        png=(d/'screen.png').read_bytes()
        need(png[:8]==b'\x89PNG\r\n\x1a\n' and len(png)>512,'No display recorded')
        result=dict(body='GFX50S II',version='2.12',mode='R23 RC1' if args.r23 else 'stock',
                    dat_sha256=DAT_HASH,application_sha256=RAM_HASH if args.r23 else None,
                    input_zip_sha256=ZIP_HASH if args.r23 else None,build=receipt,preloads=hashes,
                    scene=args.scene,extra_keys=args.keys,requested_ms=ms,instructions=steps,
                    cpu_backend=run['cpu_backend'],screen_size=struct.unpack_from('>II',png,16),
                    screen_sha256=sha(png),events=actions)
        (d/'screen.png').rename(out/'screen.png')
        if args.keep:
            (d/'private.snap').rename(out/'private.snap')
        (out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('Recorded',out/'screen.png','\nInspect the screenshot to verify the menu. No hardware was tested.')


if __name__=='__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit('Stopped. '+str(exc))
