/** Names of the machine profile fields, as used in the profile dialog. */
const FIELD_LABEL: Record<string, string> = {
  name: '名称',
  baud: '波特率',
  'pen.mode': '抬落笔方式',
  'pen.servo_up': '抬笔指令',
  'pen.servo_down': '落笔指令',
  'pen.dwell_ms': '抬落笔延时 (ms)',
  'pen.down_delay_ms': '落笔后停顿 (ms)',
  'pen.up_delay_ms': '抬笔前停顿 (ms)',
  'pen.z_up_mm': '抬笔 Z (mm)',
  'pen.z_down_mm': '落笔 Z (mm)',
  'pen.z_feed': 'Z 进给 (mm/min)',
  'pen.laser_power': '激光功率 S',
  'pen.brush.enabled': '笔锋',
  'pen.brush.start_lift_mm': '笔锋：起笔提起 (mm)',
  'pen.brush.end_lift_mm': '笔锋：收笔提起 (mm)',
  'pen.brush.turn_press_mm': '笔锋：转折加深 (mm)',
  'pen.brush.ramp_mm': '笔锋：过渡长度 (mm)',
  'workspace_mm.x': '幅面宽 (mm)',
  'workspace_mm.y': '幅面高 (mm)',
  'pen_change_pos_mm.x': '换笔位 X (mm)',
  'pen_change_pos_mm.y': '换笔位 Y (mm)',
  'paper_change_pos_mm.x': '换纸位 X (mm)',
  'paper_change_pos_mm.y': '换纸位 Y (mm)',
  origin: '零点所在纸角',
  x_axis: 'X 轴正方向',
  y_axis: 'Y 轴正方向',
  swap_xy: '对调 X/Y',
  invert_x: '左右镜像',
  invert_y: '上下镜像',
  'offset_mm.x': '整体偏移 X (mm)',
  'offset_mm.y': '整体偏移 Y (mm)',
  rotation_deg: '整体旋转 (°)',
  feed_draw: '书写速度 (mm/min)',
  feed_travel: '空移速度 (mm/min)',
  jog_feed: '点动速度 (mm/min)',
  z_jog_step_mm: 'Z 点动步长 (mm)',
  status_hz: '状态查询频率 (Hz)',
  rx_buffer: '接收缓冲 (字节)',
  stream_mode: '发送方式',
  auto_zero_on_start: '开始时自动置零',
  sleep_after_job: '完成后自动休眠',
  legacy_grbl: '兼容旧版 GRBL 0.9',
  start_gcode: '开始前自定义 G-code',
  end_gcode: '结束后自定义 G-code',
  macros: '自定义宏',
};

export function profileFieldLabel(field: string): string {
  if (field.startsWith('grbl_expected')) {
    return `固件参数校验 ${field.slice('grbl_expected.'.length)}`.trim();
  }
  if (field.startsWith('pen_offsets_mm')) {
    return `笔尖偏移 ${field.slice('pen_offsets_mm.'.length)}`.trim();
  }
  return FIELD_LABEL[field] ?? field;
}

export function formatFieldValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '无';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) {
    return value.length === 0 ? '无' : value.map((v) => v?.name ?? JSON.stringify(v)).join('、');
  }
  return typeof value === 'object' ? '无' : String(value);
}
