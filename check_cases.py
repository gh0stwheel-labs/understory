"""Run on the exported demo evidence. The application must never read gold."""
import json, sys
from pathlib import Path
from itertools import combinations
from collections import Counter

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def evaluate(output):
    gold=json.loads((Path(__file__).parent / "fixtures/mixed-50.gold.json").read_text())
    require(isinstance(output,dict) and isinstance(output.get("cases"),dict),"cases must map IDs to lists")
    def groups(data):
        for ids in data.values():
            require(isinstance(ids,list) and ids and all(type(i)==int and 1<=i<=50 for i in ids),"nonempty groups with valid message numbers required")
            require(sorted(set(ids))==ids,"message numbers must be sorted and unique within a case")
        return Counter(tuple(ids) for ids in data.values())
    g,p=groups(gold["cases"]),groups(output["cases"])
    def pairs(groups):
        return set(pair for ids in groups for pair in combinations(ids,2))
    gp,pp=pairs(g),pairs(p)
    result={"pair_f1":2*len(gp & pp)/(len(gp)+len(pp)),
            "exact_case_f1":2*sum((g & p).values())/(sum(g.values())+sum(p.values())),
            "case_count_error":abs(sum(g.values())-sum(p.values()))}
    for field in ["repeat","commitments","customer_nudges","rework"]:
        require(isinstance(output.get(field),list),f"missing {field}")
        norm=lambda a: sorted(json.dumps(x,sort_keys=True) for x in a)
        result[field+"_ok"]=norm(gold[field])==norm(output[field])
    result["all_ok"]=g==p and all(v for k,v in result.items() if k.endswith("_ok"))
    return result

if __name__=="__main__":
    if len(sys.argv)!=2:
        sys.exit("Usage: python check_cases.py cases.json")
    try:
        report=evaluate(json.loads(Path(sys.argv[1]).read_text()))
        print(json.dumps(report,indent=2))
        sys.exit(int(not report["all_ok"]))
    except (ValueError,TypeError,OSError) as exc:
        sys.exit("FAIL: "+str(exc))
