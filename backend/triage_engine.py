import json
DISCLAIMER=("Illustrative rules for synthetic-data demonstration only. Not a diagnosis, "
            "validated triage protocol, or medical advice. A qualified clinician makes all care decisions.")
def number(value,label,low,high):
    if value in (None,""): return None
    try: n=float(value)
    except (TypeError,ValueError): raise ValueError(label+" must be numeric.")
    if not low <= n <= high: raise ValueError(f"{label} must be between {low} and {high}.")
    return n
def assess_patient(d):
    # Deliberately illustrative demo thresholds; never use for real-world triage.
    spo2=number(d.get("spo2"),"SpO2",0,100)
    hr=number(d.get("hr"),"Heart rate",0,300)
    temp=number(d.get("temp"),"Temperature",25,45)
    number(d.get("rr"),"Respiratory rate",0,100)
    s=str(d.get("symptoms","")).lower(); reasons=[]
    if any(x in s for x in ("chest","breathlessness","shortness of breath")):
        reasons.append("Chest discomfort or breathing difficulty mentioned in entered symptoms.")
    if spo2 is not None and spo2 < 90: reasons.append("SpO2 below illustrative demo threshold of 90%.")
    if hr is not None and hr > 120: reasons.append("Heart rate above illustrative demo threshold of 120 BPM.")
    if temp is not None and temp >= 39: reasons.append("Temperature meets illustrative demo threshold of 39°C.")
    if any(("SpO2" in x or "Chest" in x or "breathing difficulty" in x) for x in reasons): p="P1"
    elif len(reasons)>=2: p="P2"
    elif len(reasons)==1: p="P3"
    elif any(x in s for x in ("pain","fever","dizz","weakness")): p="P4"
    else: p="P5"
    missing=[label for key,label in [("bp","Blood pressure"),("hr","Heart rate"),("spo2","SpO2"),("temp","Temperature"),("rr","Respiratory rate")] if d.get(key) in (None,"")]
    if not reasons: reasons=["No configured illustrative demo red-flag rule matched entered information."]
    labels={"P1":"Immediate review (demo label)","P2":"Very urgent review (demo label)",
            "P3":"Urgent review (demo label)","P4":"Less urgent review (demo label)","P5":"Routine review (demo label)"}
    return {"priority":p,"priority_label":labels[p],"reasons":reasons,"missing":missing,
            "reasons_json":json.dumps(reasons),"missing_json":json.dumps(missing),"disclaimer":DISCLAIMER}
