import gob_payload as gp, key_model as km
entries = {
    "version": "3.3.1", "table": [0,1,2,3,4,5,6], "id": "app-123",
    "pic": bytes([0x89,0x50,0x4E,0x47]), "secret": "abcdef0123456789abcdef0123456789",
}
blob = gp.gob_payload(entries)
print("blob len", len(blob))
print(blob.hex())
