"""Exact selected project-version binding; no project content reads."""

# A new preview cannot silently repin code changed since module import.
from hashlib import sha256 as _constants_sha256
from pathlib import Path as _ConstantsPath
try:
    _constants_load_sha=_constants_sha256(_ConstantsPath(__file__).read_bytes()).hexdigest()
except OSError:
    _constants_load_sha=None

import re
import repository_admission as repo

_VERSION=re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")

def bind(db,thread,token,pin):
    if type(pin) is not str or not _VERSION.fullmatch(pin):
        raise ValueError("Invalid selected source version.")
    # Binding is conditional on the still-current selection in the same
    # write statement. A concurrent picker replacement cannot install an old
    # token's version after the selection-change trigger has cleared it.
    with db:
        db.execute("""insert or ignore into project_version(thread,selection_id,pin)
                      select ?,?,? where exists(
                      select 1 from chat_selected_input where thread=? and selection_id=?)""",
                   (thread,token,pin,thread,token))
        same=db.execute("""select 1 from project_version v join chat_selected_input i
                           on i.thread=v.thread and i.selection_id=v.selection_id
                           where v.thread=? and v.selection_id=? and v.pin=?""",
                        (thread,token,pin)).fetchone()
    if not same:
        raise ValueError("Version differs from the first approved read. Remove and select again.")

def approved_head(path,current,bind_pin):
    """Only after explicit static consent; bounded Git metadata, no blobs."""
    current()
    root=repo.root_path(path)
    repo.git_meta(root)
    pin=repo._head(root)
    current()
    bind_pin(pin)
    current()
    return pin
