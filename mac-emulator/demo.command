#!/bin/zsh
set -eu
origin="$PWD"
cd "${0:A:h}"
if [[ "${1:-}" == '--help' ]]; then
    print 'demo.command [menu DAT | film DAT R23.zip | halo DAT R23.zip]'
    exit 0
fi
if [[ ! -f build/build.json ]]; then
    print -u2 '未找到编译完成的模拟器。请先按 mac-emulator/README.md 运行 build.py。'
    exit 1
fi
if (( $# == 0 )); then
    mode=$(/usr/bin/osascript -e 'button returned of (display dialog "打开哪一页？后两项还需要本地 R23 RC1 压缩包。" buttons {"原厂菜单", "800T 选表", "光晕开关"} default button 1)')
    case "$mode" in
        '原厂菜单') scene=menu ;;
        '800T 选表') scene=film ;;
        '光晕开关') scene=halo ;;
        *) exit 1 ;;
    esac
    dat=$(/usr/bin/osascript -e 'POSIX path of (choose file with prompt "选本地的 GFX50S II 2.12 GXUP0005.DAT")')
    if [[ "$scene" != menu ]]; then
        pack=$(/usr/bin/osascript -e 'POSIX path of (choose file with prompt "选 GFX50SII-2.12-R23-800T-RC1.zip")')
    fi
else
    scene="$1"
    dat="${2:-}"
    pack="${3:-}"
    [[ "$scene" == menu || "$scene" == film || "$scene" == halo ]] || exit 1
    [[ -n "$dat" && ( "$scene" == menu || -n "$pack" ) ]] || exit 1
    if [[ "$dat" != /* ]]; then dat="$origin/$dat"; fi
    if [[ "$scene" != menu && "$pack" != /* ]]; then pack="$origin/$pack"; fi
fi
out="runs/$(date +%Y%m%d-%H%M%S)-$scene-$$"
cmd=(python3 -IB run.py --scene "$scene" --dat "$dat" --out "$out")
if [[ "$scene" != menu ]]; then
    cmd+=(--r23 "$pack")
fi
"${cmd[@]}"
print "本次截图保存在 $PWD/$out/screen.png"
if (( $# == 0 )); then
    /usr/bin/open "$out/screen.png"
fi
