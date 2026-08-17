import aes_cbc as a
import gob_payload as gp
import key_model as km

entries = {
    "version": "3.3.1",
    "table": [0, 1, 2, 3, 4, 5, 6],
    "id": "app-123",
    "pic": bytes([0x89, 0x50, 0x4E, 0x47]),
    "secret": "abcdef0123456789abcdef0123456789",
}
kb = km.encrypt(gp.gob_payload(entries, key_order=["version", "table", "id", "pic", "secret"]))
open("t2.bin", "wb").write(kb)

info = km.load_keybin(kb)
print("decoded:", info.version, "|", info.appid, "|", info.table, "|", info.pic, "|", info.secret)
# self round trip sign
kb2 = info.sign()
info2 = km.load_keybin(kb2)
print("re-sign roundtrip ok:", info2.appid == info.appid and info2.table == info.table
      and info2.secret == info.secret and info2.pic == info.pic and info2.version == info.version)
