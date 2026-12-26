# Phone view

English | [简体中文](../phone.md)

Follow writing progress on your phone, and pause or emergency-stop the machine from it. The feature is off by default.

The phone **cannot** start or resume writing, and cannot move the machine. You can do those only on the computer.

## 1. Pairing

1. Connect the phone and the computer to the same router or Wi-Fi network.
2. In the 「写字机」 (Machine) panel on the right of the workbench, find 「手机查看」 (Phone view), click 「设置」 (Set up), then click 「开启手机查看」 (Turn on phone view).
3. Scan the QR code with the phone's camera or WeChat. The code is valid for 3 minutes and pairs one phone only; generate a new one for each additional phone.

You can pair up to 8 phones. A phone loses access immediately when you remove it or turn off phone view. Quitting InkCraft also turns off phone view, so you need to turn it on and pair again next time.
A phone that has not opened the page for 12 hours also has to be paired again.

## 2. The phone page

- **Progress**: the document name, the current page, the percentage of the page already written and the approximate time left. When filling in forms from a roster, it also shows which entry is being written.
- **Notices**: shown at the top of the page when the paper or pen needs changing, or the machine reports an alarm. You get no reminder while the page is in the background or the phone is locked.
- **Pause**: the machine stops and raises the pen. To continue, click 「续写」 (Resume) on the computer.
- **Emergency stop**: the same as the emergency stop on the computer. Afterwards, unlock the machine and set the zero point again on the computer.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/phone-progress-dark.png">
  <img alt="The phone page: document name, progress on this page and time left, with the pause and emergency stop buttons below" src="../images/phone-progress-light.png" width="300">
</picture>

After a pause or an emergency stop, the computer shows which phone it came from.

> The emergency stop on the phone depends on Wi-Fi. It does not work when the network is down, and the page then shows 「没有送达」 (Not delivered). It does not replace the emergency stop on the computer or the machine's power switch, and someone still needs to be next to the machine while it is working.

## 3. The phone cannot open the page

- **Address**: if the computer is on several networks, choose another 「电脑地址」 (Computer address) next to the QR code and scan again.
- **Firewall**: the first time you turn on phone view, Windows may ask whether to allow Python to communicate. Allow it on private networks. The current Wi-Fi network must also be set to private in the system settings.
  The port is shown in the 「手机查看」 (Phone view) window and is usually `8766`.
- **Router**: guest networks and “AP isolation” stop devices from reaching each other. Use an ordinary Wi-Fi network.
- **WSL**: if InkCraft runs in WSL, phones cannot connect by default. Set WSL networking to mirrored mode (`networkingMode=mirrored`) and allow the port in the Windows firewall.

## 4. Security

- Phone view is off by default. When it is on, only this phone page is offered to the local network, on its own port. The workbench and the rest of the API are not opened up.
- Devices that are not paired cannot see any progress or control anything.
- The connection is not encrypted. Use it only on a network you trust, and do not set up port forwarding for it.
