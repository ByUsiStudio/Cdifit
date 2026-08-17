"""Pure-Python encoder for the exact gob payload that Cloudreve's key.bin
carries:
    map[string]interface{} {
        "version": "3.3.1",      (string)
        "table":   <ints>,       ([]int)
        "id":      <appid>,      (string)
        "pic":     <png bytes>,  ([]byte)
        "secret":  <vol secret>, (string)
    }
The Go receiver decodes it with  gob.NewDecoder(r).Decode(&map[string]interface{}{}).

Implemented as a faithful port of Go's encoding/gob for exactly these types,
following Go encoder.go / encode.go / decode.go / debug.go.  Validated by the
round-trip tool in tools/keygen/verify_decode which uses Go's real gob.
"""

# --- primitive encodings (Go encode.go) ---

def uvarint(x: int) -> bytes:
    """Go encodeUint: value <=0x7F is one byte; else -bytelen byte + big-endian bytes."""
    if x <= 0x7F:
        return bytes([x])
    n = (x.bit_length() + 7) // 8
    return bytes([(-n) & 0xFF]) + x.to_bytes(n, "big")


def sint(i: int) -> bytes:
    """Go encodeInt: zigzag over uint."""
    if i < 0:
        x = ((~i) << 1) | 1   # note: Python ~ on arbitrary int is fine here
    else:
        x = i << 1
    return uvarint(x)


def enc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return uvarint(len(b)) + b


def enc_bytes(b: bytes) -> bytes:
    return uvarint(len(b)) + b


# --- builtin type ids (Go) ---
T_BOOL, T_INT, T_UINT, T_FLOAT, T_BYTES, T_STRING, T_COMPLEX, T_INTERFACE = range(1, 9)
FIRST_USER_ID = 64
ID_MAP = FIRST_USER_ID          # 64  map[string]interface{}
ID_SLICE_INT = FIRST_USER_ID + 1  # 65  []int


def p_message(body: bytes) -> bytes:
    """Go writeMessage: uint(len(body)) + body."""
    return uvarint(len(body)) + body


def common_type(tid: int) -> bytes:
    """CommonType struct: Name is empty (anonymous) so skipped; Id = tid.
    Struct starts fieldnum=-1; first sent field is Id (index 1) => delta 2."""
    return uvarint(2) + sint(tid) + uvarint(0)


def wire_map() -> bytes:
    """Body of the map[string]interface{} type definition (id 64)."""
    body = sint(-ID_MAP)          # int(-64)
    body += uvarint(4)            # wireType field 3 (MapT), from fieldnum -1
    body += uvarint(1)            # mapType field 0 (CommonType)
    body += common_type(ID_MAP)
    body += uvarint(1) + sint(T_STRING)       # field 1 Key = string (6)
    body += uvarint(1) + sint(T_INTERFACE)    # field 2 Elem = interface (8)
    body += uvarint(0)            # end mapType
    body += uvarint(0)            # end wireType
    return body


def wire_slice_int() -> bytes:
    """Body of the []int type definition (id 65)."""
    body = sint(-ID_SLICE_INT)    # int(-65)
    body += uvarint(2)            # wireType field 1 (SliceT), from fieldnum -1
    body += uvarint(1)            # sliceType field 0 (CommonType)
    body += common_type(ID_SLICE_INT)
    body += uvarint(1) + sint(T_INT)   # field 1 Elem = int (2)
    body += uvarint(0)            # end sliceType
    body += uvarint(0)            # end wireType
    return body


def gob_payload(entries, key_order=None) -> bytes:
    """Build the full gob stream for the key map.

    entries: mapping of key -> value with value types str / bytes / list[int].
    key_order: deterministic emission order for the map keys (Go emits maps in
    random order, which the decoder accepts in any order; we choose a stable one).
    """
    if key_order is None:
        ordered = sorted(entries)
    else:
        ordered = list(key_order)

    # ---- top level: EncodeValue for *map[string]interface{} ----
    # 1) sendTypeDescriptor(map) : map typedef as its own delimited message on w[0]
    stream = p_message(wire_map())

    # 2) The []int concrete type used inside an interface{} will need a type
    #    definition too.  Go writes it to the main writer as its own message
    #    (sendActualType -> writeMessage).  Emit it before the value message.
    has_slice = any(isinstance(entries[k], list) for k in ordered)
    if has_slice:
        stream += p_message(wire_slice_int())

    # 3) The map value message (byteBuf) assembled and flushed at the end.
    value_buf = b""
    value_buf += sint(ID_MAP)         # sendTypeId(map)  == int(64)
    value_buf += uvarint(0)           # encodeSingle: singleton field delta 0
    value_buf += uvarint(len(ordered))  # map count
    for k in ordered:
        value_buf += enc_str(k)       # key string value
        v = entries[k]
        if isinstance(v, str):
            tid, name, vb = T_STRING, "string", enc_str(v)
        elif isinstance(v, bytes):
            tid, name, vb = T_BYTES, "[]uint8", enc_bytes(v)
        elif isinstance(v, list):
            tid, name, vb = ID_SLICE_INT, "[]int", (
                uvarint(len(v)) + b"".join(sint(i) for i in v))
        else:
            raise TypeError("unsupported value type: %r" % (v,))
        # encodeInterface (WriteIntf): uint(nameLen)+name, then
        #   int(typeId) + writeMessage(data)  where data = uint(0)+field value
        value_buf += enc_str(name)      # uint(nameLen) + name
        value_buf += sint(tid)          # int(concreteTypeId)
        value_buf += p_message(b"\x00" + vb)  # uint(len) + (0 + value)

    stream += p_message(value_buf)      # flush map value message
    return stream
