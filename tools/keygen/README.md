# Cloudreve key.bin 生成工具 + 认证服务端

工具集，用于生成 Cloudreve 在启动时读取的 **`key.bin`** 授权文件，以及配套的
**认证/授权服务端**（复刻 Cloudreve 的 CRM/VOL 授权交互）。

> 这一套工具对应本项目 `bootstrap/app.go` 与 `pkg/vol/vol.go` 里对 `key.bin`
> 的读取逻辑：`InitApplication()` 解密/反序列化 `key.bin`，取出 `version`
> （校验 `KeyVersion`）、`table`（HashIDTable）、`id`（APPID）、`pic`（/bg 位图）
> 与 `secret`（VOL 客户端密钥），并在版本不一致时向 `pro.cloudreve.org/Api/UpdateKey`
> 申请新 key.bin、向 `pro.cloudreve.org/crm/api/vol/{secret}` 同步 VOL 授权。

---

## 一、`key.bin` 的格式（本项目代码分析结论）

读取路径在 `bootstrap/app.go`：

```go
data, _ := ioutil.ReadFile(util.RelativePath(string([]byte{107, 101, 121, 46, 98, 105, 110}))) // "key.bin"
table := deSign(data)   // -> map[string]interface{}
```

1. **加密**：`deSign` 调用 `decode(data, seed())`，即 **AES-256-CBC**：
   - key = `seed()[:32]`，IV = `seed()[:16]`
   - `seed()` 由固定的 LCG 迭代生成（`res=[8]`，`s="20210323"`，
     `res[i]=(9*res[i-1]+7)%(1<<20)`，拼接 22 个迭代值）。
   - 去 PKCS#7 填充。
2. **序列化**：解密得到的明文是 **gob 编码**的 `map[string]interface{}`，包含：
   - `version`: string —— 须等于 `pkg/conf/version.go` 的 `KeyVersion`（现值 `3.3.1`）
   - `table`:  `[]int` —— `constant.HashIDTable`（7 个 ID 类型各自的哈希置换）
   - `id`:     string —— APPID（由 `/id` 接口返回）
   - `pic`:    []byte —— PNG 位图（由 `/bg` 接口返回）
   - `secret`: string —— `vol.ClientSecret`（VOL/授权客户端密钥）
3. **版本更新**：若 `version != KeyVersion`，则
   `POST https://pro.cloudreve.org/Api/UpdateKey`，请求体
   `{"secret":..., "id":...}`，响应体直接当作新的 `key.bin` 字节写回。

**工具与 Go 解码的兼容性已通过 `tools/keygen/verify_decode`（使用 Go 原生的
`crypto/aes` + `encoding/gob`）往返验证一致。**

---

## 二、目录结构

| 文件                     | 说明                                                        |
|--------------------------|-------------------------------------------------------------|
| `keygen.py`              | 生成/检查 `key.bin` 的命令行工具（rich 输出），维护授权注册表 |
| `auth_server.py`         | 认证/授权 HTTP 服务端（rich 输出）                           |
| `key_model.py`           | `key.bin` 的 AES 加解密 + gob 编解码模型（encode/decode）    |
| `gob_payload.py`         | 纯 Python 的 gob wire 编码器（仅用于生成官方兼容 payload）   |
| `aes_cbc.py`             | 纯 Python AES-256-CBC（带 PKCS#7），无需第三方依赖           |
| `verify_decode/`         | Go 校验器：用真实 `encoding/gob` 校验生成的 key.bin          |
| `requirements.txt`       | 运行依赖（只有 `rich`）                                     |

实现 **零第三方加密依赖**：AES、gob 均为内置实现。仅终端美化用到 `rich`。

---

## 三、环境

```bash
cd tools/keygen
python -m pip install -r requirements.txt    # 只需 rich
```

Go 仅在**可选校验**时用到（`verify_decode`），生成工具本身不需要 Go。

---

## 四、`keygen.py` —— 生成 key.bin

```bash
# 生成一个随机开发授权（写入 ./key.bin，同时登记到 licenses.json）
python keygen.py make

# 指定 APPID 与 VOL 密钥（secret 通常为 32 位十六进制）
python keygen.py make --appid my-app \
    --secret 0123456789abcdef0123456789abcdef \
    --pic ./logo.png --out key.bin --label "生产授权"

# 检查/反序列化现有 key.bin
python keygen.py inspect key.bin

# 将 key.bin / 重新签名的 key.bin 输出到 stdout（便于自动化、局域网分发）
python keygen.py serve --file key.bin --base64
python keygen.py serve --secret 0123456789abcdef0123456789abcdef
```

`make` 会同步写 `licenses.json`（`tools/keygen/licenses.json`），这是认证服务端
用来判定“该 secret/APPID 是否合法”的注册表。`--secret` 默认随机生成。

---

## 五、`auth_server.py` —— 认证服务端

```bash
python auth_server.py --host 127.0.0.1 --port 9000
# 跨进程固定签名密钥（否则每次启动签名的 VOL 会变化）
KEYAUTH_SIGN_KEY=some-secret python auth_server.py --host 0.0.0.0 --port 9000
```

端点：

| 方法与路径                              | 作用                                                       |
|-----------------------------------------|-----------------------------------------------------------|
| `GET /crm/api/vol/<secret>`             | 复刻 `pkg/vol/vol.go` 的 VOL 同步，返回 `{code, data:{content, signature}}` |
| `POST /Api/UpdateKey`                   | 复刻 `bootstrap/app.go` 的更新接口；请求 `{secret,id}`，返回新 key.bin 字节 |
| `POST /api/verify`                      | **激活认证**：提交 key.bin（`application/octet-stream`，或 JSON `{key_b64}`），校验 registry + 版本 + HashIDTable，rich 面板显示结果 |
| `GET /api/licenses`                     | 列出已授权的 secrets（rich 表格）                          |
| `GET /`                                 | 简易状态页                                            |

所有请求与授权判定都用 `rich` 输出彩色日志与面板。

### 与现有代码的对接
- 把 `verify_decode` 之外的地址映射到本服务端即可：
  - 若 `bootstrap` 走到 `http://<auth>/Api/UpdateKey`，本服务端会返回新 key.bin。
  - 若程序调用 `http://<auth>/crm/api/vol/<secret>`，本服务端按注册表校验并返回
    带 HMAC 签名的 VOL 内容（`content` 为 JWT 结构、`signature` 为 HMAC-SHA256）。
- `POST /api/verify` 用于服务端主动验证明文或离线 key.bin 是否合法。

---

## 六、冒烟测试

```bash
cd tools/keygen

# 生成并登记授权
python keygen.py make --appid webapp --secret 00001111222233334444555566667777 --out k.bin

# 校验工具（真 Go 解码）
cd verify_decode && go run . ../k.bin
# => OK version="3.3.1" id="webapp" secret="0000..." table=[0 1 2 3 4 5 6] pic=

# 启动服务端
cd .. && python auth_server.py --host 127.0.0.1 --port 9000

# 另开终端：激活认证
curl -s --data-binary @k.bin http://127.0.0.1:9000/api/verify
# => {"code":0,"accepted":true,...}

# VOL 同步
curl -s http://127.0.0.1:9000/crm/api/vol/00001111222233334444555566667777

# 更新 key
curl -s -X POST -H "Content-Type: application/json" \
     -d '{"secret":"00001111222233334444555566667777","id":"webapp"}' \
     -o fresh.bin http://127.0.0.1:9000/Api/UpdateKey
```

---

## 七、安全说明

- `key.bin` 的 AES 密钥由**固定公开算法**（`seed()`）推出，属于“混淆”而非
  “加密”；真正的信任边界来自（1）密钥服务端持有的 `secret` 只有授权端才知道，
  （2）VOL 签名的 HMAC 密钥（`auth_server` 的 `--sign-key`）。请妥善保管
  `licenses.json` 与 `--sign-key`。
- 若要签发/吊销真生产授权，务必在受保护的密钥服务端执行，并启用
  `KEYAUTH_SIGN_KEY`。
