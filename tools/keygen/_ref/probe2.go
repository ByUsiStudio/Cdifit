package main

import (
	"bytes"
	"encoding/gob"
	"fmt"
)

func hex(b []byte) string {
	s := ""
	for _, v := range b {
		s += fmt.Sprintf("%02x ", v)
	}
	return s
}

func enc(name string, v any) {
	var buf bytes.Buffer
	e := gob.NewEncoder(&buf)
	_ = e.Encode(v)
	fmt.Printf("%-34s [%d] %s\n", name, buf.Len(), hex(buf.Bytes()))
}

func main() {
	enc("map[string]interface{} {a:string}", map[string]interface{}{"a": "hi"})
	enc("map[string]interface{} {a:[]int}", map[string]interface{}{"a": []int{1, 2}})
	enc("map[string]interface{} {a:[]byte}", map[string]interface{}{"a": []byte{9, 8}})
	enc("map[string]interface{} {empty}", map[string]interface{}{})
}
