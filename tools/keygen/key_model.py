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
  - encode : produce byte-identical gob + AES key.bin (tools/keygen/gob_payload.py,
             aes_cbc.py)
  - decode : parse a key.bin back into fields (used by keygen --inspect and the
             auth server verify endpoint).
The decode is a faithful port of Go's encoding/gob (decoder.go / debug.go).
"""

import gob_payload as gp    # noqa: E402 (same-dir modules)
import aes_cbc as _ae       # noqa: E402

KEY_VERSION = "3.3.1"   # pkg/conf/version.go KeyVersion
DEFAULT_TABLE = list(range(7))

# builtin type ids (gob)
T_BOOL, T_INT, T_UINT, T_FLOAT, T_BYTES, T_STRING, T_COMPLEX, T_INTERFACE = range(1, 9)

DEBUG = True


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
# Pure-Python gob decoder (subset needed for the key payload)
# ---------------------------------------------------------------------------

def _uvarint(data, pos):
    b = data[pos]
    if b <= 0x7F:
        return int(b), pos + 1
    n = 256 - b           # b in 0x80..0xff -> byte count of payload
    v = int.from_bytes(data[pos + 1:pos + 1 + n], "big")
    return v, pos + 1 + n


def _sint(data, pos):
    x, pos = _uvarint(data, pos)
    if x & 1:
        return -(x >> 1) - 1, pos
    return x >> 1, pos


class _Reader:
    """Buffered gob stream reader focused on the key payload."""

    def __init__(self, data: bytes):
        self.data = bytes(data)
        self.pos = 0
        self.buf = b""
        self.types = {}      # typeId -> ("map"|"slice", desc)
        self.root_id = None

    def _load_message(self):
        # recvMessage: uint(len) + body
        length, self.pos = _uvarint(self.data, self.pos)
        self.buf = self.data[self.pos:self.pos + length]
        self.pos += length

    def _read_common(self):
        # CommonType struct: Name(string), Id(typeId), via field deltas from -1
        fieldnum = -1
        name, tid = "", 0
        while True:
            d, self.buf_at = self._uvarint_buf()
            if d == 0:
                break
            fieldnum += d
            if fieldnum == 0:
                ln, _ = self._uvarint_buf()
                name = self.buf[:ln].decode("utf-8", "replace")
                self.buf = self.buf[ln:]
            elif fieldnum == 1:
                tid = self._sint_buf()
            else:
                raise ValueError("bad common field delta")
        return name, tid

    # buf helpers that mutate self.buf
    def _uvarint_buf(self):
        b = self.buf[0]
        self.buf = self.buf[1:]
        if b <= 0x7F:
            return int(b), None
        n = 256 - b
        v = int.from_bytes(self.buf[:n], "big")
        self.buf = self.buf[n:]
        return v, None

    def _sint_buf(self):
        x, _ = self._uvarint_buf()
        if x & 1:
            return -(x >> 1) - 1
        return x >> 1

    def _recv_type(self, type_id):
        # WireType struct: field delta -> kind (0 array,1 slice,2 struct,3 map,...)
        d = self._uvarint_buf()[0]
        # fieldnum from -1
        field = -1 + d
        if field == 1:            # SliceT
            delta = self._uvarint_buf()[0]   # delta(1) -> CommonType field
            name, _ = self._read_common()
            delta = self._uvarint_buf()[0]   # delta(1) -> Elem
            elem = self._sint_buf()
            self._uvarint_buf()              # delta(0) end sliceType
            self._uvarint_buf()              # delta(0) end wireType
            self.types[type_id] = ("slice", name, elem, None)
        elif field == 3:          # MapT
            self._uvarint_buf()              # delta(1)
            name, _ = self._read_common()
            self._uvarint_buf()              # delta(1) -> Key
            key = self._sint_buf()
            self._uvarint_buf()              # delta(1) -> Elem
            elem = self._sint_buf()
            self._uvarint_buf()              # delta(0) end mapType
            self._uvarint_buf()              # delta(0) end wireType
            self.types[type_id] = ("map", name, key, elem)
        else:
            # Only map/slice appear in our payload.
            raise ValueError("unexpected wire type field %d" % field)

    def _type_sequence(self, is_interface):
        # returns the value type id
        while True:
            if not self.buf:
                self._load_message()
                if not self.buf:
                    return -1
            if DEBUG:
                print("   _ts(buf head)=%s" % self.buf[:8].hex())
            idv = self._sint_buf()
            if idv >= 0:
                return idv
            # type definition for -id
            typ = -idv
            if typ in self.types:
                # already known (won't happen for our produced stream)
                pass
            self._recv_type(typ)
            if not self.buf and is_interface:
                self._load_message()

    # -- value decoding --
    def _decode_string(self):
        ln = self._uvarint_buf()[0]
        s = self.buf[:ln].decode("utf-8", "replace")
        self.buf = self.buf[ln:]
        return s

    def _decode_bytes(self):
        ln = self._uvarint_buf()[0]
        b = self.buf[:ln]
        self.buf = self.buf[ln:]
        return b

    def _decode_int(self):
        return self._sint_buf()

    def _decode_value(self, type_id):
        if type_id == T_STRING:
            return self._decode_string()
        if type_id == T_BYTES:
            return self._decode_bytes()
        if type_id == T_INT:
            return self._decode_int()
        if type_id == T_INTERFACE:
            return self._decode_interface()
        kind = self.types.get(type_id)
        if kind is None:
            # builtin others treated loosely
            return None
        if kind[0] == "slice":
            self._uvarint_buf()          # singleton 0
            cnt = self._uvarint_buf()[0]
            return [self._decode_value(kind[2]) for _ in range(cnt)]
        if kind[0] == "map":
            self._uvarint_buf()          # singleton 0
            cnt = self._uvarint_buf()[0]
            key_id, elem_id = kind[2], kind[3]
            out = {}
            for _ in range(cnt):
                k = self._decode_value(key_id)
                v = self._decode_value(elem_id)
                out[k] = v
            return out
        return None

    def _decode_interface(self):
        ln = self._uvarint_buf()[0]
        name = self.buf[:ln].decode("utf-8", "replace")
        self.buf = self.buf[ln:]
        concrete_id = self._type_sequence(is_interface=True)
        # DelimitedValue
        if DEBUG:
            print("  interface name=", name, "concrete_id=", concrete_id,
                  "buf=", self.buf[:16].hex())
        vlen = self._uvarint_buf()[0]
        body = self.buf[:vlen]
        self.buf = self.buf[vlen:]
        if DEBUG:
            print("  iface value body(%d)=%s" % (vlen, body.hex()))
        sub = _Reader(body)
        sub.types = self.types
        sub._uvarint_buf()
        return sub._decode_value(concrete_id)

    def decode_map(self):
        """Return the decoded dict at the top level (map[string]interface{})."""
        self._load_message()  # first delimited message (type def(s))
        idv = self._type_sequence(is_interface=False)
        if idv < 0:
            idv = self._type_sequence(is_interface=False)
        kind = self.types.get(idv)
        if kind is not None and kind[0] == "map":
            self._uvarint_buf()          # singleton 0
            cnt = self._uvarint_buf()[0]
            key_id, elem_id = kind[2], kind[3]
            out = {}
            for _ in range(cnt):
                k = self._decode_value(key_id)
                if DEBUG:
                    print("   map key: %r  remaining: %s"
                          % (k, self.buf[:10].hex()))
                v = self._decode_value(elem_id)
                out[k] = v
            return out
        raise ValueError("top-level value is not a map")


def load_keybin(keybin: bytes) -> KeyInfo:
    plain = decrypt(keybin)
    fields = _Reader(plain).decode_map()
    return KeyInfo(
        version=fields.get("version", ""),
        table=fields.get("table", None),
        appid=fields.get("id", ""),
        pic=fields.get("pic", b""),
        secret=fields.get("secret", ""),
    )
