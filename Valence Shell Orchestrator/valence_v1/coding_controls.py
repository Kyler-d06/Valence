"""Small allowlisted per-job preferences and non-authoritative token telemetry."""
import json
from pathlib import Path

DEFAULT={"completion_cap":0,"temperature":0}
CAPS=(0,512,768,1024,1300)
TEMPERATURES=(0,0.1,0.2)

def validate(settings):
    if (type(settings) is not dict or set(settings)!=set(DEFAULT)
        or type(settings["completion_cap"]) is not int or settings["completion_cap"] not in CAPS
        or type(settings["temperature"]) not in (int,float) or settings["temperature"] not in TEMPERATURES):
        raise ValueError("Unsupported coding settings")
    return dict(settings)

def totals(events):
    """Unknown counts stay unknown; never substitute zero for missing usage."""
    answer={"calls":len(events)}
    for key in ("prompt_tokens","completion_tokens","total_tokens"):
        values=[x.get("usage",{}).get(key) for x in events]
        answer[key]=sum(values) if values and all(type(v) is int and v>=0 for v in values) else None
    return answer

def instrument(lane,settings,folder):
    settings=validate(settings)
    original=lane.request
    events=[]
    def request(route,data=None,timeout=90):
        if route=="/v1/chat/completions" and data is not None:
            if settings["completion_cap"]:
                data["max_tokens"]=min(data["max_tokens"],settings["completion_cap"])
            data["temperature"]=settings["temperature"]
        response=original(route,data,timeout)
        if route=="/v1/chat/completions" and data is not None:
            events.append(dict(model=data["model"],usage=response.get("usage",{})))
            # This is display telemetry, never an approval/verification input.
            target=folder/"token-usage.json"
            tmp=folder/"token-usage.pending"
            tmp.write_text(json.dumps(events),encoding="utf8")
            tmp.replace(target)
        return response
    lane.request=request

def telemetry(folder):
    path=folder/"token-usage.json"
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>65536:return None
        events=json.loads(path.read_text(encoding="utf8"))
        if not isinstance(events,list) or not all(isinstance(e,dict) and isinstance(e.get("usage"),dict) for e in events):return None
        return totals(events)
    except (OSError,ValueError,TypeError):return None
