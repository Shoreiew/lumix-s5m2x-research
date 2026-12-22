#!/bin/sh
# Start standard mainline QCA Rome Bluetooth HCI on /dev/ttyUSI0 (replaces factory bt/Fluoride)
# Prerequisite: bluetooth.ko, btqca.ko, hci_uart.ko loaded; factory bt stopped.
set -e

killall bt btproperty 2>/dev/null || true

modprobe bluetooth 2>/dev/null || insmod /lib/modules/$(uname -r)/kernel/net/bluetooth/bluetooth.ko
modprobe btqca 2>/dev/null || insmod /lib/modules/$(uname -r)/kernel/drivers/bluetooth/btqca.ko
modprobe hci_uart 2>/dev/null || insmod /lib/modules/$(uname -r)/kernel/drivers/bluetooth/hci_uart.ko

# Ensure QCA Rome firmware is discoverable at /lib/firmware/qca/rampatch_usb_*.bin or nvm_tlv_*.bin
# Factory path: /lib/firmware/ar3k/rampatch_tlv_tf_1.1.tlv
if [ ! -e /lib/firmware/qca/rampatch_tlv_tf_1.1.tlv ] && [ -e /lib/firmware/ar3k/rampatch_tlv_tf_1.1.tlv ]; then
    mkdir -p /lib/firmware/qca
    ln -sf /lib/firmware/ar3k/rampatch_tlv_tf_1.1.tlv /lib/firmware/qca/rampatch_tlv_tf_1.1.tlv
fi

# Attach UART HCI with hardware flow control (DTB uart-flow-enable is set on usio_uart@e700010)
btattach -B /dev/ttyUSI0 -P qca -S 3000000 &
sleep 2
hciconfig hci0 up || true
hciconfig -a
