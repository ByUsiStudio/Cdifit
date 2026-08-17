package main

import (
	"bytes"
	"encoding/gob"
	"fmt"
	"reflect"
)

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

	// Decode back into the same kind of map to confirm round-trip.
	var out map[string]interface{}
	m2 := map[string]interface{}{}
	dec := gob.NewDecoder(bytes.NewReader(raw))
	if err := dec.Decode(&m2); err != nil {
		fmt.Println("decode err:", err)
	}
	out = m2
	for k, v := range out {
		fmt.Printf("%s => type=%T val=%v\n", k, v, v)
	}
	// print gob string type table by encoding a couple of standalone types
	fmt.Println("---- interface{} of string ----")
	var b2 bytes.Buffer
	var s interface{} = "hello"
	e2 := gob.NewEncoder(&b2)
	_ = e2.Encode(&s)
	fmt.Println(b2.Bytes())

	fmt.Println("---- map[string] string (no interface) ----")
	var b3 bytes.Buffer
	e3 := gob.NewEncoder(&b3)
	_ = e3.Encode(map[string]string{"a": "b"})
	fmt.Println(b3.Bytes())

	fmt.Println("---- map[string]int ----")
	var b4 bytes.Buffer
	e4 := gob.NewEncoder(&b4)
	_ = e4.Encode(map[string]int{"a": 1})
	fmt.Println(b4.Bytes())

	fmt.Println("---- map[string][]int ----")
	var b5 bytes.Buffer
	e5 := gob.NewEncoder(&b5)
	_ = e5.Encode(map[string][]int{"a": []int{1, 2}})
	fmt.Println(b5.Bytes())

	_ = reflect.TypeOf
	_ = raw
}
