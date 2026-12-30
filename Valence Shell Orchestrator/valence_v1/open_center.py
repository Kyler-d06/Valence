"""Launch original local Command Center. Explicit workspace setup grants metadata selection only."""
from pathlib import Path
import argparse,json,os,stat
from server import Engine,DEMO,serve
from campaign import ROOT


def _local_state_root(path):
    # Resolve metadata before any directory creation; never create through a redirected ancestor.
    if path.resolve()!=path.absolute() or (path.exists() and (not path.is_dir() or path.is_symlink() or getattr(path,"is_junction",lambda:False)())):
        raise ValueError("Redirected local state directory")
    path.mkdir(exist_ok=True,parents=True)
    if path.resolve()!=path.absolute():raise ValueError("Local state directory changed")


def setup_workspace(value,name="Workspace"):
    import selected_input as picker
    path=picker._fixed_path(value)
    home=Path.home()
    forbidden={home,*home.parents,*(home/x for x in ("Desktop","Documents","Downloads","AppData"))}
    if path in forbidden or path.resolve(strict=True)!=path or not stat.S_ISDIR(picker._plain(path).st_mode):
        raise ValueError("Choose an exact ordinary owned project folder, not a home/system/root directory")
    if not isinstance(name,str) or not name or len(name)>80 or not name.isprintable() or name=="Agentic System":
        raise ValueError("Choose a distinct workspace name")
    _local_state_root(ROOT)
    config=ROOT/"workspaces.json"
    if config.exists():raise ValueError("Workspace mapping already exists; no automatic replacement. Review and manage it explicitly.")
    with config.open("x",encoding="utf-8") as stream:
        json.dump({name:str(path)},stream);stream.flush();os.fsync(stream.fileno())
    picker.workspace_scope(ROOT,name)
    print("Workspace registered for metadata selection; each content read still requires native approval.")


def main():
    p=argparse.ArgumentParser(description="Valence offline local Command Center")
    p.add_argument("--workspace",help="Deliberately approve one exact absolute owned folder for metadata-only selection on first run")
    p.add_argument("--name",default="Workspace")
    p.add_argument("--port",type=int,default=0)
    args=p.parse_args()
    if args.workspace:setup_workspace(args.workspace,args.name)
    _local_state_root(ROOT)
    _local_state_root(DEMO)
    engine=Engine(DEMO,limits=dict(ram=256,disk=64,vram=512))
    with serve(engine,args.port) as local:
        print("Open http://127.0.0.1:"+str(local.server_port)+"/center in your browser.",flush=True)
        try:local.serve_forever()
        except KeyboardInterrupt:pass

if __name__=="__main__":main()
