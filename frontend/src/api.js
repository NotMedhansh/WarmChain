// The API URL comes from the build environment (VITE_API_URL). No secrets live here:
// the admin token is typed by the presenter and kept only in sessionStorage.
export const API = (import.meta.env.VITE_API_URL || 'http://localhost:8787').replace(/\/$/, '')
export const IS_LOCAL = /localhost|127\.0\.0\.1/.test(API)

export const getToken = () => sessionStorage.getItem('wc-admin') || ''
export const setToken = (t) => sessionStorage.setItem('wc-admin', t)

export async function call(method, path, body, extraHeaders = {}) {
  const headers = { 'content-type': 'application/json', ...extraHeaders }
  if (path.startsWith('/admin') || extraHeaders.admin) headers['x-admin-token'] = getToken()
  delete headers.admin
  const res = await fetch(API + path, {
    method, headers, body: method === 'GET' ? undefined : JSON.stringify(body || {}),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`)
  return data
}

// Shrink photos in the browser so uploads are small and a Bedrock call stays cheap.
export function resizeImage(file, max = 1024) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => {
      const scale = Math.min(1, max / Math.max(img.width, img.height))
      const c = document.createElement('canvas')
      c.width = Math.round(img.width * scale)
      c.height = Math.round(img.height * scale)
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height)
      resolve(c.toDataURL('image/jpeg', 0.82))
      URL.revokeObjectURL(img.src)
    }
    img.onerror = () => reject(new Error('Could not read that image'))
    img.src = URL.createObjectURL(file)
  })
}
