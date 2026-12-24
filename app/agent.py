# -*- coding: utf-8 -*-
"""에이전트(Claude Code 등)용 명령: start / stop / restart / status. 창과 브라우저를 열지 않는다. 결과는 JSON 한 줄."""
import json, sys, time
import mstudio


def report(**extra):
    s = mstudio.status()
    out = {"on": bool(s), "url": mstudio.URL}
    if s:
        out.update(version=s["version"], pid=s.get("pid"), old_code=s.get("build") != mstudio.BUILD)
    print(json.dumps({**out, **extra}, ensure_ascii=False))
    return bool(s)


def start():
    if not mstudio.status():
        mstudio.spawn_background()
        end = time.time() + 20
        while time.time() < end and not mstudio.status():
            time.sleep(0.3)
    return report()


def stop():
    if mstudio.status():
        mstudio.request_quit()
    return not report()


def main():
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    if cmd == "start":
        ok = start()
    elif cmd == "stop":
        ok = stop()
    elif cmd == "restart":
        if mstudio.status() and not mstudio.request_quit():
            report(error="끄지 못했어요.")
            sys.exit(1)
        ok = start()
    elif cmd == "status":
        report()
        ok = True
    else:
        print("agent.py start | stop | restart | status")
        ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
