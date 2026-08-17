package main

import (
	"bytes"
	"encoding/gob"
	"fmt"
)

func main() {
	// Structurally identical to what key.bin's gob payload must be:
	// map[string]interface{} decoded by bootstrap.deSign.
	m := map[string]interface{}{
		"version": "3.3.1",
		"table":   []int{0, 1, 2, 3, 4, 5, 6},
		"id":      "test-app-id",
		"pic":     []byte{0x89, 0x50, 0x4E, 0x47}, // sample png magic
		"secret":  "0123456789abcdef0123456789abcdef",
	}
	var buf bytes.Buffer
	enc := gob.NewEncoder(&buf)
	if err := enc.Encode(&m); err != nil {
		panic(err)
	}
	fmt.Println(buf.Bytes())
}
