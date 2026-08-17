"""Standalone test: build the gob payload, encrypt to key.bin, then ask the
real Go verify_decode (which uses Go's crypto/aes + gob) to decode it."""
import gob_payload as gp
import aes_cbc as a

entries = {
    "version": "3.3.1",
    "table": [0, 1, 2, 3, 4, 5, 6],
    "id": "test-app-id",
    "pic": bytes([0x89, 0x50, 0x4E, 0x47]),
    "secret": "0123456789abcdef0123456789abcdef",
}
order = ["version", "table", "id", "pic", "secret"]

blob = gp.gob_payload(entries, key_order=order)
keybin = a.gen_keybin(blob)
open("test_key.bin", "wb").write(keybin)
print("gob blob   (%d B): %s" % (len(blob), blob.hex()))
print("key.bin    (%d B): %s" % (len(keybin), keybin.hex()))
