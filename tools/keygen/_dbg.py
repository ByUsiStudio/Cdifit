import gob_payload as gp, key_model as km, aes_cbc as a

entries = {
    "version": "3.3.1",
    "table": [0, 1, 2, 3, 4, 5, 6],
    "id": "app-123",
    "pic": bytes([0x89, 0x50, 0x4E, 0x47]),
    "secret": "abcdef0123456789abcdef0123456789",
}
kb = km.encrypt(gp.gob_payload(entries))
plain = km.decrypt(kb)
print("plain hex:", plain[:80].hex(), "..." )
r = km._Reader(plain)
# manual walk: skip typedefs to find value
r._load_message()           # msg1 map typedef (or could be value if no typedef msg)
print("buf1 len", len(r.buf))
import pdb
