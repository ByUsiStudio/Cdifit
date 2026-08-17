"""Shared model + crypto for Cloudreve-style key.bin.

Cloudreve reads key.bin at bootstrap (bootstrap/app.go):
  - the file is AES-256-CBC encrypted with a deterministic key derived from a
    fixed LCG seed (seed()) and IV = key[:16]
  - the plaintext is a gob-encoded map[string]interface{} carrying:
        version : str   -- must equal pkg/conf/version.go KeyVersion (3.3.1)
        table   : []int -- HashIDTable
        id      : str   -- APPID (served by /id)
        pic     : bytes -- PNG matrix image (served by /bg)
        secret  : str   -- VOL / licensing client secret (vol.ClientSecret)

This module implements both directions for exactly that payload:
  - encode : produce byte-identical gob + AES key.bin (gob_payload.py, aes_cbc.py)
  - decode : parse a key.bin back into fields (used by keygen --inspect and the
             auth server verify endpoint).  Faithful port of Go's encoding/gob
             (decoder.go / debug.go) for the subset of types used here.
"""

import gob_payload as gp        # noqa: E402
import aes_cbc as _ae           # noqa: E402

KEY_VERSION = "3.3.1"           # pkg/conf/version.go KeyVersion
DEFAULT_TABLE = list(range(7))

T_BOOL, T_INT, T_UINT, T_FLOAT, T_BYTES, T_STRING, T_COMPLEX, T_INTERFACE = range(1, 9)


def default_hashid_table():
    return list(DEFAULT_TABLE)


def encrypt(gob_payload: bytes) -> bytes:
    return _ae.gen_keybin(gob_payload)


def decrypt(keybin: bytes) -> bytes:
    seed = _ae.seed_key()
    return _ae.aes_256_cbc_decrypt(keybin, seed[:32], seed[:16])


class KeyInfo:
    def __init__(self, version=KEY_VERSION, table=None, appid="", pic=b"",
                 secret=""):
        self.version = version
        self.table = list(table) if table is not None else default_hashid_table()
        self.appid = appid
        self.pic = bytes(pic)
        self.secret = secret

    def to_entries(self):
        return {"version": self.version, "table": self.table,
                "id": self.appid, "pic": self.pic, "secret": self.secret}

    def gob_payload(self):
        return gp.gob_payload(self.to_entries())

    def sign(self) -> bytes:
        return encrypt(self.gob_payload())


# ---------------------------------------------------------------------------
# Pure-Python gob decoder (subset for the key payload)
# ---------------------------------------------------------------------------

def _uvarint(data, pos):
    b = data[pos]
    if b <= 0x7F:
        return int(b), pos + 1
    n = 256 - b                       # 0x80..0xff marker -> payload byte count
    v = int.from_bytes(data[pos + 1:pos + 1 + n], "big")
    return v, pos + 1 + n


class _Reader:
    """Buffered gob stream reader focused on the key payload."""

    def __init__(self):
        self.data = b""
        self.pos = 0
        self.buf = b""
        self.types = {}

    def set_body(self, body: bytes):
        self.buf = bytes(body)
        return self

    def load_message(self):
        length, self.pos = _uvarint(self.data, self.pos)
        self.buf = self.data[self.pos:self.pos + length]
        self.pos += length

    # -- low level (operate on self.buf) --
    def _uint(self):
        b = self.buf[0]
        self.buf = self.buf[1:]
        if b <= 0x7F:
            return int(b)
        n = 256 - b
        v = int.from_bytes(self.buf[:n], "big")
        self.buf = self.buf[n:]
        return v

    def _sint(self):
        x = self._uint()
        if x & 1:
            return -(x >> 1) - 1
        return x >> 1

    def _str(self):
        ln = self._uint()
        s = self.buf[:ln].decode("utf-8", "replace")
        self.buf = self.buf[ln:]
        return s

    def _bytes(self):
        ln = self._uint()
        b = self.buf[:ln]
        self.buf = self.buf[ln:]
        return b

    # -- type definitions --
    def _read_common(self):
        fieldnum = -1
        name, tid = "", 0
        while True:
            d = self._uint()
            if d == 0:
                break
            fieldnum += d
            if fieldnum == 0:
                name = self._str()
            elif fieldnum == 1:
                tid = self._sint()
        return name, tid

    def _recv_type(self, type_id):
        d = self._uint()
        field = -1 + d
        if field == 1:                 # slice type
            self._uint()               # delta(1) CommonType
            name, _ = self._read_common()
            self._uint()               # delta(1) Elem
            elem = self._sint()
            self._uint()               # 0 end slice
            self._uint()               # 0 end wire
            self.types[type_id] = ("slice", name, elem)
        elif field == 3:               # map type
            self._uint()               # delta(1) CommonType
            name, _ = self._read_common()
            self._uint()               # delta(1) Key
            key = self._sint()
            self._uint()               # delta(1) Elem
            elem = self._sint()
            self._uint()               # 0 end map
            self._uint()               # 0 end wire
            self.types[type_id] = ("map", name, key, elem)
        else:
            raise ValueError("unsupported WireType field %d" % field)

    def _type_sequence(self, is_interface):
        """Reads the type id of the next value, parsing type definitions as
        needed; returns -1 at end."""
        while True:
            if not self.buf:
                self.load_message()
                if not self.buf:
                    return -1
            idv = self._sint()
            if idv >= 0:
                return idv
            self._recv_type(-idv)
            # For interface context, Go may absorb the value count into the next
            # message; we mirror by reloading if the buffer is exhausted.
            if not self.buf and is_interface:
                self.load_message()

    # -- value decoding (fieldValue: no leading singleton) --
    def decode_value(self, type_id):
        if type_id == T_STRING:
            return self._str()
        if type_id == T_BYTES:
            return self._bytes()
        if type_id == T_INT:
            return self._sint()
        if type_id == T_INTERFACE:
            return self.decode_interface()
        kind = self.types.get(type_id)
        if kind is None:
            raise ValueError("unknown type id %d" % type_id)
        if kind[0] == "slice":
            cnt = self._uint()
            return [self.decode_value(kind[2]) for _ in range(cnt)]
        if kind[0] == "map":
            cnt = self._uint()
            kk, vv = kind[2], kind[3]
            out = {}
            for _ in range(cnt):
                k = self.decode_value(kk)
                out[k] = self.decode_value(vv)
            return out
        raise ValueError("unsupported value kind %s" % (kind[0],))

    def decode_interface(self):
        # NonNilInterfaceValue: name + TypeSequence + int(concreteId) +
        # DelimitedValue = uint(len) ( uint(0) + fieldValue )
        name = self._str()
        concrete_id = self._type_sequence(is_interface=True)
        vlen = self._uint()
        body = self.buf[:vlen]
        self.buf = self.buf[vlen:]
        sub = _Reader().set_body(body)
        sub.types = self.types
        sub._uint()                    # singleton 0
        return sub.decode_value(concrete_id)

    # -- top level --
    def decode_root(self):
        self.load_message()            # first message (type def(s))
        idv = self._type_sequence(is_interface=False)
        kind = self.types.get(idv)
        if kind is None or kind[0] != "map":
            raise ValueError("top-level value is not a gob map")
        self._uint()                   # top-level singleton 0
        return self.decode_value(idv)


def load_keybin(keybin: bytes) -> KeyInfo:
    plain = decrypt(keybin)
    root = _Reader()
    root.data = plain
    fields = root.decode_root()
    return KeyInfo(
        version=fields.get("version", ""),
        table=fields.get("table", None),
        appid=fields.get("id", ""),
        pic=fields.get("pic", b""),
        secret=fields.get("secret", ""),
    )
