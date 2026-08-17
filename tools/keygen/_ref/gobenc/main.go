// Command gobenc reads a JSON document on stdin describing a
// map[string]interface{} where every value is one of:
//   - string
//   - array of integers   ([]int)
//   - array of bytes      (raw []byte, e.g. png)
// and prints the exact gob wire bytes to stdout as hex.
//
// It is used only to generate authoritative gob reference bytes for
// verifying the Python gob encoder.
package main

import (
	"bytes"
	"encoding/gob"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
)

type spec struct {
	Version string      `json:"version"`
	Table   []int       `json:"table"`
	ID      string      `json:"id"`
	Pic     []byte      `json:"pic"`
	Secret  string      `json:"secret"`
}

func main() {
	var s spec
	if err := json.NewDecoder(os.Stdin).Decode(&s); err != nil {
		fmt.Fprintln(os.Stderr, "json error:", err)
		os.Exit(1)
	}
	m := map[string]interface{}{
		"version": s.Version,
		"table":   s.Table,
		"id":      s.ID,
		"pic":     s.Pic,
		"secret":  s.Secret,
	}
	var buf bytes.Buffer
	enc := gob.NewEncoder(&buf)
	if err := enc.Encode(&m); err != nil {
		fmt.Fprintln(os.Stderr, "gob error:", err)
		os.Exit(1)
	}
	fmt.Print(hex.EncodeToString(buf.Bytes()))
}
