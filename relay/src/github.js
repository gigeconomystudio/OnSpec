// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Filing an issue as the OnSpec bot GitHub App, with Web Crypto only (no packages).

const b64url = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")
const text64 = (s) => b64url(new TextEncoder().encode(s))

function derLength(n) {
  if (n < 0x80) return [n]
  const out = []
  for (; n > 0; n >>= 8) out.unshift(n & 0xff)
  return [0x80 | out.length, ...out]
}
const der = (tag, body) => [tag, ...derLength(body.length), ...body]

// GitHub hands out PKCS#1 keys ("BEGIN RSA PRIVATE KEY"); Web Crypto imports PKCS#8.
function pkcs8(pem) {
  const raw = Uint8Array.from(atob(pem.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "")), (c) => c.charCodeAt(0))
  if (!pem.includes("BEGIN RSA PRIVATE KEY")) return raw
  const rsa = [0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00]
  return new Uint8Array(der(0x30, [0x02, 0x01, 0x00, ...rsa, ...der(0x04, [...raw])]))
}

export async function appJwt(appId, pem, now = Math.floor(Date.now() / 1000)) {
  const key = await crypto.subtle.importKey("pkcs8", pkcs8(pem), { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
                                            false, ["sign"])
  const unsigned = `${text64(JSON.stringify({ alg: "RS256", typ: "JWT" }))}.` +
                   `${text64(JSON.stringify({ iat: now - 60, exp: now + 540, iss: String(appId) }))}`
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(unsigned))
  return `${unsigned}.${b64url(signature)}`
}

const headers = (auth) => ({ authorization: auth, accept: "application/vnd.github+json",
                             "user-agent": "onspec-relay", "x-github-api-version": "2022-11-28" })

// The issue's address, or null if GitHub said no.
export async function fileIssue(env, title, body, fetch, labels = ["hardware", "via-relay"]) {
  const api = "https://api.github.com"
  const jwt = await appJwt(env.GITHUB_APP_ID, env.GITHUB_APP_KEY)
  const install = await fetch(`${api}/repos/${env.REPO}/installation`, { headers: headers(`Bearer ${jwt}`) })
  if (!install.ok) return null
  const { id } = await install.json()
  const tokenRes = await fetch(`${api}/app/installations/${id}/access_tokens`,
                               { method: "POST", headers: headers(`Bearer ${jwt}`) })
  if (!tokenRes.ok) return null
  const { token } = await tokenRes.json()
  const issue = await fetch(`${api}/repos/${env.REPO}/issues`, {
    method: "POST", headers: { ...headers(`Bearer ${token}`), "content-type": "application/json" },
    body: JSON.stringify({ title, body, labels }),
  })
  if (!issue.ok) return null
  return (await issue.json()).html_url || ""
}
