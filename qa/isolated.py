"""Run a command against the real HTTP handler with a disposable, loopback-only library."""
import asyncio, functools, ipaddress, os, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'app'))
import server

async def main():
    with tempfile.TemporaryDirectory(prefix='afeng-qa-') as tmp:
        (root/"evidence").mkdir(exist_ok=True)
        server.DATA=Path(tmp)
        server.NETWORK=ipaddress.ip_network('127.0.0.0/8')
        server.address=lambda:'127.0.0.1'
        desk=server.Desk()
        desk.apply('editor',dict(action='push',rev=0,title='先把这一段讲好',text='先把这一段讲好。\n\n'+('我在阳台录视频，每次停下来想一想，提词器就等我说完。这一句读完了，也能留一点时间给自己。'*5)+'\n\n最后一段。'))
        desk.apply('reader',dict(action='jump',value=1,rev=1))
        async with await asyncio.start_server(functools.partial(server.handle,desk),'127.0.0.1',0) as srv:
            server.PORT=srv.sockets[0].getsockname()[1]
            env=dict(os.environ,AFENG_TEST_URL=f'http://127.0.0.1:{server.PORT}')
            p=await asyncio.create_subprocess_exec(*sys.argv[1:],env=env,cwd=root)
            try:
                return await asyncio.wait_for(p.wait(),timeout=75)
            finally:
                if p.returncode is None:
                    p.kill()
                    await p.wait()
if __name__=='__main__':
    sys.exit(asyncio.run(main()))
