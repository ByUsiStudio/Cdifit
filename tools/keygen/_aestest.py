import aes_cbc as a
key=bytes(range(32))
pt=bytes.fromhex("00112233445566778899aabbccddeeff")
c=a.AES256(key)
print("expected 8ea2b7ca516745bfeafc49904b496089")
print("got      ", c.encrypt_block(pt).hex())
