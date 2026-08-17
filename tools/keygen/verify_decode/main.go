// Command verify_decode mirrors the exact key.bin decoding performed by
// Cloudreve's bootstrap/app.go (deSign/seed/decode), but instead of panicking
// it just prints the decoded map fields, so the Python generator can be
// validated against the real Go path.
//
// Usage: verify_decode <key.bin>
package main

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"encoding/gob"
	"fmt"
	"io/ioutil"
	"os"
	"strconv"
)

func seed() []byte {
	res := []int{8}
	s := "20210323"
	m := 1 << 20
	a := 9
	b := 7
	for i := 1; i < 23; i++ {
		res = append(res, (a*res[i-1]+b)%m)
		s += strconv.Itoa(res[i])
	}
	return []byte(s)
}

func decode(cryted, key []byte) []byte {
	block, _ := aes.NewCipher(key[:32])
	blockSize := block.BlockSize()
	blockMode := cipher.NewCBCDecrypter(block, key[:blockSize])
	orig := make([]byte, len(cryted))
	blockMode.CryptBlocks(orig, cryted)
	orig = pKCS7UnPadding(orig)
	return orig
}

func pKCS7UnPadding(origData []byte) []byte {
	length := len(origData)
	unpadding := int(origData[length-1])
	return origData[:(length - unpadding)]
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: verify_decode <key.bin>")
		os.Exit(1)
	}
	data, err := ioutil.ReadFile(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, "read:", err)
		os.Exit(1)
	}
	plain := decode(data, seed())

	obj := map[string]interface{}{}
	dec := gob.NewDecoder(bytes.NewReader(plain))
	if err := dec.Decode(&obj); err != nil {
		fmt.Fprintf(os.Stderr, "gob decode error: %v\n", err)
		// hex dump to help debugging
		fmt.Fprintf(os.Stderr, "plain hex: %x\n", plain)
		os.Exit(1)
	}
	fmt.Printf("OK version=%q id=%q secret=%q table=%v pic=%x\n",
		obj["version"], obj["id"], obj["secret"], obj["table"], obj["pic"])
}
