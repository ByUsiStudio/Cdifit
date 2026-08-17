package main

import (
	"bytes"
	"encoding/gob"
	"fmt"
	"io"
)

type reader struct {
	data []byte
	pos  int
}

func (r *reader) Read(p []byte) (int, error) {
	if r.pos >= len(r.data) {
		return 0, io.EOF
	}
	n := copy(p, r.data[r.pos:])
	r.pos += n
	return n, nil
}

func main() {
	m := map[string]interface{}{
		"version": "3.3.1",
		"table":   []int{0, 1, 2, 3, 4, 5, 6},
		"id":      "test-app-id",
		"pic":     []byte{0x89, 0x50, 0x4E, 0x47},
		"secret":  "0123456789abcdef0123456789abcdef",
	}
	var buf bytes.Buffer
	enc := gob.NewEncoder(&buf)
	_ = enc.Encode(&m)
	raw := buf.Bytes()
	fmt.Printf("total %d bytes\n", len(raw))

	// Re-decode message-by-message to find lengths.
	dec := gob.NewDecoder(io.Reader(&reader{data: raw}))
	// gob decodes the whole payload as type table + one value, not per-message.
	// Instead, manually scan: the gob type table & data are concatenated.
	var out map[string]interface{}
	if err := dec.Decode(&out); err != nil {
		fmt.Println("decode err:", err)
	}
	for k, v := range out {
		fmt.Printf("field %s = %v (%T)\n", k, v, v)
	}
}
