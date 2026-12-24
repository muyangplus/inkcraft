/** The one list of keyboard and mouse shortcuts shown in the app. Keep docs/user_guide.md in step. */

export interface ShortcutItem {
  /** Alternatives; keys inside one entry are pressed together. */
  keys: string[][];
  label: string;
  danger?: boolean;
}

export interface ShortcutGroup {
  title: string;
  note?: string;
  items: ShortcutItem[];
}

export const SHORTCUT_GROUPS: ShortcutGroup[] = [
  {
    title: '书写与安全',
    note: '所有视图下都有效',
    items: [
      { keys: [['Esc']], label: '写字机运动中：急停', danger: true },
      { keys: [['Shift', '空格']], label: '暂停 / 续写' },
    ],
  },
  {
    title: '切换与窗口',
    note: '所有视图下都有效',
    items: [
      { keys: [['Alt', '1'], ['Alt', '2'], ['Alt', '3']], label: '画布 / 分屏 / 文稿' },
      { keys: [['Alt', '4']], label: '打开或关闭书写历史' },
      { keys: [['Alt', '5']], label: '打开或关闭书写队列' },
      { keys: [['Alt', 'A']], label: '打开或关闭 AI 写作' },
      { keys: [['?']], label: '打开或关闭本说明' },
      { keys: [['Esc']], label: '写字机静止时：关闭弹窗、取消当前工具' },
    ],
  },
  {
    title: '浏览画布',
    items: [
      { keys: [['左键拖拽'], ['空格', '拖拽']], label: '移动工作区' },
      { keys: [['滚轮'], ['+'], ['-']], label: '缩放' },
      { keys: [['0'], ['1']], label: '适应窗口 / 100% 实际尺寸' },
      { keys: [['['], [']']], label: '上一页 / 下一页' },
      { keys: [['Alt', '['], ['Alt', ']']], label: '上一处 / 下一处缺字' },
      { keys: [['K']], label: '播放 / 暂停书写顺序预演' },
    ],
  },
  {
    title: '编辑画布',
    items: [
      { keys: [['M']], label: '框选几行或一块，只写这部分；加选按住 Shift，减选按住 Alt' },
      { keys: [['R'], ['V']], label: '框选书写区域 / 拖拽画布' },
      { keys: [['Delete'], ['Backspace']], label: '删除选中的区域' },
      { keys: [['T'], ['B'], ['U']], label: '显示或隐藏空移 / 外框 / 底稿' },
      { keys: [['方向键']], label: '套打时微调选中的内容，加 Shift 步长更大' },
    ],
  },
  {
    title: '手写板录字',
    note: '在录字窗口中有效，不会移动写字机',
    items: [
      { keys: [['Enter'], ['空格']], label: '下一遍，或下一个没写的字' },
      { keys: [['←'], ['→']], label: '上一个 / 下一个字' },
      { keys: [['Backspace'], ['Ctrl', 'Z']], label: '撤销一笔' },
    ],
  },
  {
    title: '编辑文稿',
    note: '分屏或文稿视图中，光标不在输入框里时有效',
    items: [{ keys: [['Ctrl', 'Z'], ['Ctrl', 'Shift', 'Z']], label: '撤销 / 重做对文稿的修改' }],
  },
  {
    title: '微调字形',
    note: '在微调窗口中有效，不会移动写字机',
    items: [
      { keys: [['方向键']], label: '移动选中的点、笔画或整字，加 Shift 步长更大' },
      { keys: [['Delete'], ['Backspace']], label: '删除选中的点或笔画' },
      { keys: [['Ctrl', 'Z'], ['Ctrl', 'Shift', 'Z']], label: '撤销 / 重做' },
    ],
  },
  {
    title: '键盘移动写字机',
    note: '需先在写字机面板开启「键盘控制」',
    items: [
      { keys: [['W'], ['A'], ['S'], ['D'], ['方向键']], label: '点动' },
      { keys: [['P']], label: '抬笔 / 落笔' },
    ],
  },
];
