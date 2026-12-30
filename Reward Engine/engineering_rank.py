"""Apply the Reward Engine utility-density rule to measured diagnostics."""
import math

def score(issues,size,failures=0):
    feasible=sum("invalid escape" in e[2] for e in issues)
    risk=1+len(issues)-feasible+failures
    value=min(20,len(issues)*2)
    seconds=1+size/16000
    return round(value*(1+feasible)/(risk*math.sqrt(seconds)),6)
