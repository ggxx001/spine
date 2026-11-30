// 脊髓命令（dsh-spine-cmd）
// 2026-12-01 她定：这条命令不再当 CLI 用（动词她自己会直接跟我说），改成「加载脊髓 skill」——
// 一敲 /spine，把 SKILL.md 全文送进当前会话，等于当场读完那份 skill，工具本来就是常驻的。
// 拆掉：删目录 + profile 里去掉依赖与 bundle 两项即可。

import { readFileSync } from 'node:fs'
import { join } from 'node:path'

export const name = 'spine-cmd'
export const inject = ['commands']

const SKILL_MD = '<WORKSPACE>\\.agents\\skills\\spine\\SKILL.md'

const HEADER = [
  '/spine —— 脊髓 skill 已加载（工具常驻：spine 工具 / python 工具\\界面反射\\脊髓统.py / 快读 127.0.0.1:8826）',
  '',
  '接下来按这份 skill 干活：回执是证据不是裁决，动手前说得出三句，失败两次停手，宏先 --dry。',
  '',
  '---'
].join('\n')

export function apply(ctx) {
  ctx.effect(
    () =>
      ctx.commands.register({
        name: 'spine',
        description: '加载脊髓 skill：把 SKILL.md 全文送进当前会话（动词不用记，直接跟我说要做什么）',
        input: { hint: '[直接回车；可带一句备注，例如：/spine 盯一下B站上传页]' },
        handler: async (invocation) => {
          const note = String(invocation?.rawInput ?? '').replace(/^\/?spine\b/i, '').trim()
          let body
          try {
            body = readFileSync(SKILL_MD, 'utf8')
          } catch (error) {
            return {
              kind: 'error',
              text: '找不到脊髓 skill：' + SKILL_MD + '（' + (error?.message ?? String(error)) + '）',
            }
          }
          const parts = [HEADER, body.trim()]
          if (note) parts.push('', '本次备注：' + note)
          return { kind: 'success', text: parts.join('\n') }
        },
      }),
    'spine-cmd: /spine 加载 skill',
  )
}
