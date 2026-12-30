import { modelPacks } from './modelPacks.js'
import { existsSync } from 'node:fs'
import { defineConfig } from 'vite'

// 有自己產生的資料就用 out，否則用庫內附的樣區。
const local = new URL('../out/region/index.json', import.meta.url)
const data = existsSync(local) ? '../out' : '../sample'
export default defineConfig({
  plugins: [modelPacks(new URL(data + '/', import.meta.url))],
  base: './',
  publicDir: data,
  server: { host: '127.0.0.1', port: 8871, strictPort: true },
  preview: { host: '127.0.0.1', port: 8871, strictPort: true },
  build: { target: 'es2022' },
  worker: { format: 'es' },
})
