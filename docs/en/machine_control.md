# Connecting and controlling the machine

English | [简体中文](../machine_control.md)

InkCraft drives GRBL 1.1 writing machines over a USB serial port (GRBL 0.9 also works). All the parameters of a machine are stored in a **machine profile**,
which you can edit in the workbench under 「写字机 → 机器参数」 (Machine → Machine parameters).

## 1. First connection

1. Install the USB serial driver (CH340 for most machines, CP210x is also common) and plug in the machine.
2. In the 「写字机」 (Machine) panel, choose a machine profile. Leave the serial port on 「自动识别串口」 (Detect the serial port automatically), not 「仿真机」 (Simulator), and click 「连接」 (Connect). The COM number changes with the USB socket, so you do not need to choose it yourself.
3. Open 「机器参数 → GRBL 固件参数」 (Machine parameters → GRBL firmware settings), click read, and check that the steps (`$100–$102`), speed and acceleration match the machine.
4. Check the directions. In 「移动与设 0 点」 (Move and set zero), press 「↓」; the pen should move toward the bottom of the paper. If it moves the other way, change 「机器 +Y 方向」 (Machine +Y direction).
   With stepper Z pen control, also press 「Z↓」 and check that the nib moves toward the paper. Then test 「抬笔」 (Raise pen) and 「落笔」 (Lower pen), and adjust the pen-down height in 「机器参数」 (Machine parameters).
5. Move the nib to the top-left corner of the paper and click 「设为 0 点」 (Set as zero point), or turn on 「开始时自动置零」 (Zero automatically at start). Run 「外框试跑」 (Frame check) to confirm the range, then start writing.
6. If the written size is wrong, or lines are broken or shaky, adjust the machine with 「写字机 → 校准」 (Machine → Calibration); see [section 5](#5-calibration).

## 2. Built-in machine profiles

| Profile | Pen control | Description |
| --- | --- | --- |
| `kx_grbl_stepper_z` 奎享兼容 · 步进Z (KuiXiang-compatible, stepper Z) | Stepper Z (Z0 up / Z4.5 down, Z speed 2200) | Origin at the top left, writing downward is -Y; no extra dwell (so that `$1=25` does not release the stepper and let a spring-loaded pen holder bounce back), with a gentle Z descent that suits both short strokes and slightly uneven paper; writing 2600, travel 6000, jog 4000 mm/min; zeroes automatically at start |
| `kx_grbl_laser` 奎享兼容 · 激光 (KuiXiang-compatible, laser) | `M3 S1000` / `M5` | Otherwise the same as above |
| `corexy_servo_a4` CoreXY A4 舵机 (CoreXY A4 servo) | `M5` up / `M3 S90` down | Traditional CoreXY machine whose coordinates are always positive |
| `gantry_z_a3` 龙门 A3 步进Z (Gantry A3 stepper Z) | `G0 Z5` up / `G1 Z0` down | Gantry machine whose coordinates are always positive |

These are generic factory values. Adjust them to your own machine. You can apply a template with one click at the top of the 「机器参数」 (Machine parameters) window.

## 3. Machine profile parameters

| Category | Parameter | Description |
| --- | --- | --- |
| Serial | `port`, `baud` | With `port = auto`, the USB serial port is detected when connecting |
| Pen control | `pen.mode` | `servo`: custom M commands; `z`: stepper Z (`G0 Z<up>` / `G1 Z<down> F<speed>`); `laser`: `M3 S<power>` / `M5` |
| Pen control | `z_up_mm`, `z_down_mm`, `z_feed`, `laser_power` | Machines that raise the pen at Z0 and lower it toward Z+ are supported |
| Timing | `dwell_ms`, `down_delay_ms`, `up_delay_ms` | Time for the mechanism to settle, pause after lowering the pen (for ink to flow), pause before raising it |
| Speed | `feed_draw`, `feed_travel`, `jog_feed`, `z_jog_step_mm` | Writing, travel and jog speeds, and the Z jog step |
| Coordinates | `origin`, `x_axis`, `y_axis`, `swap_xy` | Which of the four paper corners is the zero point, which side of the page machine +X / +Y point to, swapping X and Y |
| Coordinates | `offset_mm`, `rotation_deg`, `invert_x/y` | Overall offset, rotation around the center of the page (to correct crooked paper), horizontal / vertical mirroring |
| Range | `workspace_mm`, `pen_change_pos_mm`, `paper_change_pos_mm` | Work area (soft limits), pen-change position, paper-change position (page coordinates) |
| Process | `auto_zero_on_start`, `sleep_after_job` | `G92 X0 Y0` at the start; `$SLP` sleep when finished |
| Sending | `stream_mode` | `char_count`: character-counting flow control (default); `line`: single step, waiting for `ok` after each line |
| Extension | `start_gcode`, `end_gcode`, `macros` | Custom start and end code (separated by line breaks or `;`); up to 8 macros, run with one click in 「移动与设 0 点」 (Move and set zero) |
| Compatibility | `legacy_grbl`, `grbl_expected` | Force GRBL 0.9 behavior (also detected from the welcome message); expected firmware settings to check when connecting |

The full definition of the coordinate conversion is in the [Feature map](FEATURES.md#3-coordinate-conventions).

## 4. Firmware settings

「机器参数 → GRBL 固件参数」 (Machine parameters → GRBL firmware settings) reads `$$` and shows the name of each setting. Change a value and click write (`$N=value`). The settings are stored in the controller's EEPROM and apply to all host software, so note the original values before you change them.

The following settings are checked automatically when connecting, and you are told if something needs attention:

| Situation | Effect | What to do |
| --- | --- | --- |
| `$1 < 255`, and the dwell for raising and lowering the pen reaches `$1` milliseconds (stepper Z) | The stepper loses power when it stops, and a spring-loaded pen holder can bounce back | Keep the dwell at 0 ms, or set `$1=255` |
| `$10` does not report the buffer count | The free buffer space cannot be shown | Set `$10=3` |
| `$32=1` (servo pen control) | PWM is switched off during travel, which affects the servo angle | Set `$32=0` |
| `$32=0` (laser pen control) | Travel moves leave lines | Set `$32=1` |
| `$3`, `$13`, `$100`–`$102` differ from `grbl_expected` in the profile | You may be connected to the wrong machine | Make sure that the connected machine is the one the profile is for |

InkCraft adapts to the following differences automatically, with nothing to set:

- **Reports in inches (`$13=1`)**: when connecting, the unit that the firmware actually reports is checked with a `G92` that causes no movement. If it reports inches, values are converted to millimeters. Custom firmware such as KuiXiang's may set `$13=1` but still report millimeters, and is then not converted.
- **Report format**: both numeric (`error:N`, `ALARM:N`) and text reports (`error: Setting disabled`, `ALARM: Abort during cycle`) are recognized.
- **Firmware without a welcome message**: the version and buffer size are read with `$I`. A controller in `$SLP` sleep is woken with a soft reset.
- **Machines without limit switches (`$20=0`, `$22=0`)**: you can jog to any position and then set zero. If you click 「$H 回零」 ($H homing) by mistake, you are told immediately instead of waiting for a timeout.

## 5. Calibration

Open 「校准」 (Calibration) in the 「写字机」 (Machine) panel. It has size calibration, a pen-down test, nib offset and brush effect, and you can do just one of them. For each, first place a piece of scrap paper, move the nib to the paper corner used as the zero point and click 「设为 0 点」 (Set as zero point).
The pattern starts 10 mm from this corner and is not affected by the overall offset and rotation in the profile. It does not start if it would leave the work area. While drawing, emergency stops, alarms and disconnections are handled as in a frame check. No job record is created, and the checkpoint of an unfinished job is not overwritten.

### Size calibration

1. Click 「画线」 (Draw lines). The machine draws a horizontal and a vertical line with short ticks at both ends. The default length is a long round number within the work area, up to 200 mm; you can also enter your own.
2. Measure the distance between the ticks with a ruler and enter the measured length. You can fill in just one direction.
3. Check the error and the old and new steps, then confirm to write `$100` / `$101`. New steps = old steps × intended length ÷ measured length. If X and Y are swapped, the values go to the corresponding axes automatically.
4. The zero point is lost after writing, so set it again. You can draw the lines once more to verify. Click 「恢复旧步数」 (Restore old steps) to go back.

No adjustment is needed if the error is within the reading error of a ruler (0.3 mm). If the deviation is more than 20%, nothing is written; check your reading and the machine parameters first. Steps cannot be written if they cannot be read from the firmware.

### Pen-down test

1. Click 「开始试写」 (Start test). The machine draws a small grid. The rows are the pen pressure, numbered 1–5 from light to heavy. The columns are the writing speed, lettered A–D from slow to fast.
2. Compare the labels on the paper, choose a cell whose lines are continuous, without breaks or shaking, and confirm to save it to the current machine profile.

| Pen control | Parameter changed in each row |
| --- | --- |
| Stepper Z | `z_down_mm` |
| Servo | The S value in `servo_down`; without an S value, only speeds are compared |
| Laser | `laser_power` |

The heaviest row presses harder than your current setting. Press the emergency stop if it is too heavy.

### Nib offset

With multiple pens, the nib of each pen ends up in a slightly different position after mounting, so colors do not line up. Turn on multiple pens in 「笔迹」 (Handwriting) first, then measure once:

1. Mount the first pen, set the zero point and click 「画刻度」 (Draw scales). For each of the other pens it draws two crosses with millimeter scales, the upper row for measuring and the lower row for checking. After this, do not move the paper or set the zero point again.
2. Mount the pen for the given number, check the pen-down height and click 「画十字」 (Draw cross). Read how far the cross is from the center of the scale: right and down are positive, left and up are negative, up to ±10 mm.
3. When you have read every pen, click 「保存偏差」 (Save offsets), then use 「核对」 (Check) to draw in the lower row. The cross should fall on the center of the scale. If it is still off by some amount, add that amount to the previous value.

The offsets are stored per pen in the current machine profile. Measure again after changing a refill or the pen clamp. Compensation is relative to the pen that was mounted when the zero point was set. So each time before you set the zero point (or do a paper alignment),
mount the first pen named in the control bar. When resuming from a checkpoint, mount the pen named on the checkpoint card before setting the zero point.

### Brush effect

This works only with stepper Z pen control, and needs a soft-tip or brush pen. It is off by default.

1. First choose the pen-down height with the pen-down test. It is the depth in the middle of a stroke.
2. Enter the lift at the start, the lift at the end, the extra depth at turns and the transition length, then click 「开始试写」 (Start test). The three rows use 0.5, 1 and 1.5 times the values you entered; anything beyond the allowed range is written at the limit.
3. Choose the best row and save it. This turns the brush effect on. You can turn it off at any time.

When strokes are ordered for the shortest writing time, strokes that touch are joined into one, and there is no brush effect at the joints. We recommend clicking 「改为保留笔顺」 (Keep the stroke order instead).

### Acceptance test on a real machine

So far, calibration has been verified only on the simulator. The first time you use it on a real machine, stay next to the emergency stop and check the following:

1. Place a piece of scrap paper, move to its corner, raise the pen and set the zero point.
2. Draw the lines. Check that they run horizontally and vertically on the paper and do not leave it.
3. Measure the lengths and write the new steps. Check that the interface asks you to set the zero point again.
4. Set the zero point again and draw once more. Check that the error is about 0.3 mm.
5. Click 「恢复旧步数」 (Restore old steps) and check in the firmware settings that `$100` / `$101` are back to their old values. Then decide whether to write the new ones again.
6. Place a new piece of scrap paper, set the zero point and start the pen-down test. Press the emergency stop partway through and check that the machine stops immediately and raises the pen.
7. Unlock, set the zero point again and run the whole test. Check that the labels on the paper match the interface, and that the rows go from light to heavy.
8. Choose a cell, save it and write a short text to check the result.
9. Nib offset: measure two pens as described above. When checking, the cross should be within 0.3 mm of the center of the scale. Then write a document in two colors and check that they line up.
10. In the previous step, press the emergency stop once while the second pen is writing. Unlock, set the zero point with the second pen, resume, and check that everything still lines up.
11. Brush effect: start the test with small values. Check that the three rows go from weak to strong, and that turns do not damage the nib or tear the paper. Press the emergency stop once during the test, and check that the pen leaves the paper without hitting the upper limit.

## 6. Paper alignment

When you fill in a printed form, it is hard to place the paper perfectly straight every time. After aligning with two points on the paper, writing, the frame check, 「移至第 N 页起笔处」 (Move to the start of page N) and the nib position on the canvas all use the actual position of the paper.
The alignment is kept only in memory. It does not change the machine profile, or the shift, rotation and scale of the overlay layout. Field regions are also written at the aligned position.

1. Lay out the document, place the paper and hold it down, move the nib to the paper corner and click 「设为 0 点」 (Set as zero point).
2. In 「写字机 → 套打对位」 (Machine → Paper alignment), click 「两点对位」 (Two-point alignment). On the canvas, click two points that are easy to recognize, such as the top-left and bottom-right corners of the form.
3. Click 「移到附近」 (Move near it), then adjust with the arrow keys (0.1 mm at the finest). You can lower the pen to check. When the nib is on the same point of the paper, click 「记录」 (Record), and the machine raises the pen. Do this for both points.
4. Check the rotation, the distance between the points and the error, click 「使用这次对位」 (Use this alignment), and run the frame check again.

| Situation | Result |
| --- | --- |
| The two points are less than 40 mm apart | Not accepted |
| The measured distance differs from the canvas by more than 0.5% | Can be used, but a size calibration first is recommended |
| The measured distance differs from the canvas by more than 5% | Not accepted; check whether you aligned the wrong point |
| The rotation is more than 15° | Not accepted; place the paper straighter |
| The content is outside the machine's travel after alignment | Frame check and writing are not possible |
| The paper size of this page differs from the one used for alignment | Writing is not possible; align again or clear the alignment |
| The start or end code in the profile changes the zero point or the steps | Alignment cannot be used |

- **When it is lost**: setting the zero point again (including sending `G92` from the command box or a macro), an emergency stop, soft reset, alarm, disconnection, homing, changing the steps, switching the machine profile, or changing the direction, mirroring, offset or rotation in the profile all clear the alignment, and you are told so. While it is in effect, the top bar shows 「已对位」 (Aligned), and you can click 「清除」 (Clear) at any time, except while writing.
- **Automatic zeroing**: 「开始时自动置零」 (Zero automatically at start) is skipped while an alignment is in effect.
- **Several pages**: all pages use the same alignment, so every sheet must be placed in the same position. We recommend fixing the paper corner with a stop or tape.
- **Resuming from a checkpoint**: if the job used an alignment, set the zero point and align again before resuming. If it did not, clear the alignment before resuming.
- **Double-sided writing**: cannot be started while an alignment is in effect, because the alignment of the front does not apply to the back.
- **Parking positions**: the positions for finishing, changing pens and changing paper are not affected by the alignment.

### Acceptance test for paper alignment

So far, paper alignment has been verified only on the simulator. The first time you use it on a real machine, stay next to the emergency stop and check the following with a scrap form:

1. Do a size calibration first. Then place the form crooked by 2°–3° on purpose, fix it and set the zero point.
2. Click two opposite corners of the form. Line them up with 「移到附近」 (Move near it) and 0.1 mm steps, and record them. Check that the pen is raised after each one.
3. Check that the rotation shown is in the direction the paper is turned and that the error is within 0.5 mm, then turn the alignment on.
4. Run the frame check. The nib should follow the crooked form without leaving the paper.
5. Write a few fields and check that they are inside the boxes.
6. Write again and press the emergency stop partway through. Check that the machine stops immediately and raises the pen, and that 「已对位」 (Aligned) disappears.
7. Unlock and set the zero point. Check that you cannot resume before aligning again. After aligning, resume from the checkpoint and check that the strokes join up.
8. Set the zero point again and check that the alignment is cleared and that you are told.

## 7. Safe operation

### Before writing

- **Servo wiring**: `M5` (PWM=0) should raise the pen, so that the nib lifts automatically at power-on, on an alarm or after a soft reset.
- **Laser pen control**: wear safety goggles and set `$32=1`.
- **Frame check**: before writing, the machine moves around the bounding rectangle of the page's content with the pen raised, so that you can check the position of the paper and the work area.

### Emergency stop and alarms

- **Emergency stop**: sends a soft reset (`0x18`) immediately. With stepper Z pen control, the pen always retracts in the raising direction once the restart message arrives. This also works for machines that lower the pen toward Z+.
  While the machine is moving, pressing `Esc` does the same as clicking the emergency stop button. After removing the cause, you must unlock (`$X`) and set the zero point again before you can write.
- **The emergency stop was not delivered**: if you see this message (「急停没有送达」), cut the power to the machine immediately.
- **Limit alarm**: remove the cause, then click unlock. Unlocking resets the controller and the zero point is lost, so click 「设为 0 点」 (Set as zero point) again.
- **Unexpected controller restart** (unstable power, interference): the job stops automatically and a checkpoint is saved. Check the power supply, unlock, set the zero point again, then resume from the checkpoint.

### Pausing and changing pens

1. Click 「暂停」 (Pause) and wait until the machine has stopped completely.
2. Click 「换笔」 (Change pen). The pen moves to the pen-change position. Change the refill and test raising and lowering the pen.
3. Click 「换笔完成，回位续写」 (Pen changed, return and resume). Writing continues from where it stopped.

You cannot change the X/Y zero point during this time, so that the rest of the content is not shifted. On stepper Z machines you can jog the Z axis and set the height of the new pen as the Z zero point.

### Resuming from a checkpoint

After an emergency stop, alarm, abort, power failure or program exit, you can continue on the same sheet from the checkpoint:

1. Unlock or reconnect, and make sure that the paper has not moved.
2. Move the nib to the top-left corner of the paper and click 「设为 0 点」 (Set as zero point); an emergency stop or power cycle clears the previous zero point. If the job used a paper alignment, align again as well.
3. On the 「上次作业未写完」 (Last job unfinished) card, click 「移至断点」 (Move to checkpoint) and check the position with the pen raised.
4. Click 「从断点续写」 (Resume from checkpoint). Resuming does not zero automatically, even if 「开始时自动置零」 (Zero automatically at start) is on in the profile.

The checkpoint is calculated from the actual position of the nib, not from the commands sent, so a few strokes may be written twice. After a power failure, it is at most about 1 second or 20 strokes behind. If you are not sure of the position, move the starting stroke back a little.
Only the checkpoint of the latest job is kept. Once you start a new job, the old checkpoint is no longer shown.

### Writing only a selected part

1. Click 「选内容」 (Select content, `M`) on the canvas and drag a box around a few lines or an area. A stroke is selected only if its midpoint is inside the box. The number of selected strokes is shown at the bottom.
2. Put the original sheet back in its place, keep the zero point unchanged and click 「外框试跑」 (Frame check) first to check the position.
3. Click 「开始书写」 (Start writing). Only the selected strokes are written.

The zero point is lost after a disconnection, emergency stop or restart. In that case, move the nib to the original zero point and set it again before filling in the missing part.

### Writing queue

1. Click 「加入队列」 (Add to queue) to queue the current writing range, then open the next document and add it too.
2. Press `Alt+5` to open the queue, where you can change the order or remove entries.
3. After each document, the machine stops at the paper-change position. Change the paper, and the pen if needed, then click 「纸已放好，开始写」 (Paper is ready, start writing). Place the paper in the same position as the previous sheet.

If a document was not finished, you can resume it first. Once you start the next one, you can no longer resume it from its checkpoint.

### Double-sided writing

When the writing range has several pages, you can tick 「双面」 (Double-sided) next to 「开始书写」 (Start writing). With a single page, or without the tick, pages are written in numerical order.

1. All odd pages are written first. After each sheet, stack it face up on the finished sheets, with later sheets on top.
2. When the fronts are done, turn the whole stack over sideways, like turning the page of a book. The top edge of the paper stays on the same side.
3. Take sheets from the top one by one and place them with the blank side up. The backs are written in the order of pages 2, 4, 6 and so on.

The prompt for changing paper always says which sheet to place and which page will be written. Resuming after an interruption follows the same order. Note the following:

- **Odd number of pages**: the back of the last sheet is empty. After turning the stack over, it is at the very bottom, and you do not need to place it again.
- **Starting from an even page**: the front of this page is not in the stack you just wrote. Find that sheet as described in the prompt.
- **Multiple pens**: the prompt for changing paper or turning the stack also names the pen to change to, and you confirm only once. The order of pens on each page is planned for writing pages in numerical order, so double-sided writing may need a few more pen changes.
- **Paper alignment**: cannot be used together with double-sided writing. Turning the paper over swaps its left and right edges, so the offset and rotation measured on the front no longer apply. Clear the alignment first. If you need it, turn off double-sided writing, write the fronts and backs separately,
  and set the zero point and align again after turning the stack over.
- **Filling in forms from a roster**: possible only if each copy consists of complete front and back pairs, such as a two-page form. If each copy has only one page, or the empty back of some copies was skipped,
  double-sided writing would put different people's content on the same sheet. It therefore cannot be started; turn off double-sided writing.

### Writing reminders

When the paper or pen needs changing, everything has been written, or the machine reports an alarm or error, the workbench plays a sound and shows a desktop notification. You can turn each on or off in 「设置 → 外观与提醒」 (Settings → Appearance and reminders).

- If both the paper and the pen need changing, you are reminded once, with both stated. After the fronts of a double-sided job, it says 「请翻面」 (Turn the stack over) and which page the backs start from.
- The workbench page must stay open, though it can be in the background. There are no reminders after you close it.
- After you refresh the page, the browser requires you to click it once before sounds can play.
- Desktop notifications need permission from the browser, and work only on the local address (`127.0.0.1`) or an HTTPS page.
- Reminders do not replace supervision. The first time you write, or after changing paper or pens, stay nearby and check that writing goes well.

### Writing again

In 「历史」 (History), click 「重写」 (Write again) to load the content, settings and page numbers from that time. The machine does not move. Place new paper, set the zero point, then click 「开始书写」 (Start writing).
This does not affect the checkpoint of an unfinished job, but once you start writing again, the old checkpoint is no longer shown.

## 8. KuiXiang compatibility

GRBL machines that were driven by KuiXiang (奎享雕刻) can be used with InkCraft directly, **without installing, importing or depending on any KuiXiang file**.
This support was implemented independently, based on the descriptions of the configuration options published in `default.properties` in its installation directory and on the GRBL 1.1 protocol. None of its program code, fonts or user data were used.

| KuiXiang setting | InkCraft equivalent |
| --- | --- |
| 笔控类型 (pen control type): 舵机 / 步进电机 / 激光 (servo / stepper / laser) | `pen.mode` = `servo` / `z` / `laser` |
| zOn / zOff / zSpeed | `z_down_mm` / `z_up_mm` / `z_feed` |
| laser_power | `pen.laser_power` |
| tool_on_delay / tool_off_delay | `down_delay_ms` / `up_delay_ms` |
| feed_rate / jog_speed | `feed_draw` / `jog_feed` |
| Z 点动步长 (Z jog step) | `z_jog_step_mm` |
| 坐标系位置 (position of the coordinate system): 左上 / 右上 / 左下 / 右下 (top left / top right / bottom left / bottom right) | `origin`; a KuiXiang “左上” (top left) machine corresponds to `y_axis = up` (writing downward is -Y) |
| 对调 XY / 反转 X / 反转 Y (swap XY / invert X / invert Y) | `swap_xy` / `x_axis` / `y_axis` |
| 横纵坐标偏移、旋转 (horizontal and vertical offset, rotation) | `offset_mm`, `rotation_deg` |
| auto_set_zero / autoSleep / single_step_command | `auto_zero_on_start` / `sleep_after_job` / `stream_mode = line` |
| 开始前 / 结束后自定义代码、宏 1–3 (custom code before the start / after the end, macros 1–3) | `start_gcode` / `end_gcode`, `macros` |
| 兼容旧版 GRBL (compatible with old GRBL) | `legacy_grbl` |
| GRBL 参数设置 (GRBL settings) | The 「GRBL 固件参数」 (GRBL firmware settings) panel |
| 字体 + 概率 (font + probability) | 「笔迹 → 多字体混写」 (Handwriting → Mixed handwriting) |
| TXT 编码 GBK (TXT encoding GBK) | Detected automatically when importing |

“奎享雕刻” (KuiXiang) is a trademark of its owner. KuiXiang `.gfont` fonts are in an encrypted format, and InkCraft does not read them.
