# the two lumens drawn earlier in the viewer (through its own route), and a colleague's QuPath file for CRC_27b
import json, urllib.request, os
W=os.environ["W"]; P=json.load(open(W+"/polys.json")); A="http://127.0.0.1:"+os.environ["PV_PORT"]; C="#e6399b"
def post(u,b): 
    r=urllib.request.Request(A+u,json.dumps(b).encode(),{"Content-Type":"application/json"}); return json.load(urllib.request.urlopen(r))
ring=lambda p:[p+[p[0]]]
rev=json.load(urllib.request.urlopen(A+"/plugins/roi/api/state?datasource=CRC_27"))["revision"]
ops=[{"op":"category.create","category":{"id":"lumen","label":"Lumen","color":C}}]+[{"op":"roi.create","image":"default","feature":{"id":f"roi-lumen-{i+1}","category_id":"lumen","name":f"Lumen {i+1}","geometry":{"type":"Polygon","coordinates":ring(P["CRC_27"][k])}}} for i,k in enumerate(("big","edge"))]
print(post("/plugins/roi/api/operations",{"datasource":"CRC_27","base_revision":rev,"operations":ops}))
fc={"type":"FeatureCollection","features":[{"type":"Feature","id":f"00000000-0000-4000-8000-00000000000{i+1}","geometry":{"type":"Polygon","coordinates":ring(P["CRC_27b"][k])},"properties":{"objectType":"annotation","name":f"Lumen {i+1}","classification":{"name":"Lumen","color":[230,57,155]}}} for i,k in enumerate(("M1","M2","M3","M4","M5"))]}
json.dump(fc,open(W+"/CRC_27b.geojson","w"))
