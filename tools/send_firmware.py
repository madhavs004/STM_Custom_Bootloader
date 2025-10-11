#!/usr/bin/env python3
"""
Simple firmware uploader for the custom bootloader frame protocol.
Sends BL_HEADER, BL_PAYLOAD frames (16-byte payload), then BL_UPDATE_DONE.

Usage:
  python send_firmware.py --port COM3 --baud 115200 --file app.bin --version 0x00010001

Notes:
- Requires pyserial: pip install pyserial
- The script computes CRC32 with Python's binascii.crc32. If your bootloader's
  CRC (HAL CRC hardware) uses a different initial/final XOR, the CRC may not
  match; see the README for troubleshooting.
"""
import argparse
import struct
import serial
import time
import os
import binascii

# Frame constants (must match frames.h)
BL_START_OF_FRAME = 0x45444459
BL_END_OF_FRAME   = 0x46414952
BL_HEADER         = 0xFEEDEDDE
BL_STATUS_CHECK   = 0x4b4b4b4b
BL_START_UPDATE   = 0xBA5EBA11
BL_PAYLOAD        = 0xDEADBEEF
BL_UPDATE_DONE    = 0xDEADDADE
BL_ACK_FRAME      = 0x45634AED
BL_NACK_FRAME     = 0x43636AEA
PAYLOAD_LEN = 16

FRAME_STRUCT = '<I I H 16s I I'  # start, id, len, payload[16], crc, end
FRAME_SIZE = struct.calcsize(FRAME_STRUCT)


def make_frame(frame_id, payload_bytes):
    payload = payload_bytes.ljust(PAYLOAD_LEN, b'\xFF')[:PAYLOAD_LEN]
    # compute crc32 of payload (Python binascii)
    crc = binascii.crc32(payload) & 0xFFFFFFFF
    return struct.pack(FRAME_STRUCT, BL_START_OF_FRAME, frame_id, len(payload_bytes), payload, crc, BL_END_OF_FRAME)


def send_and_wait_ack(ser, frame, timeout=2.0):
    ser.write(frame)
    ser.flush()
    # try to read a response frame (FRAME_SIZE bytes)
    ser.timeout = timeout
    try:
        resp = ser.read(FRAME_SIZE)
        if len(resp) != FRAME_SIZE:
            print('No full response received (len=%d)' % len(resp))
            return False, None
        s_of, fid, plen, payload, crc, eof = struct.unpack(FRAME_STRUCT, resp)
        return True, fid
    except Exception as e:
        print('Exception while waiting for ack:', e)
        return False, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', required=True)
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--file', required=True)
    parser.add_argument('--version', type=lambda x: int(x,0), default=0x00010000)
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print('File not found:', args.file)
        return

    with open(args.file, 'rb') as f:
        data = f.read()

    fw_size = len(data)
    fw_version = args.version
    print('Firmware size:', fw_size, 'version: 0x%08X' % fw_version)

    ser = serial.Serial(args.port, args.baud, timeout=0.1)
    time.sleep(0.1)

    # Send BL_HEADER (payload contains fw_size and fw_version, remaining bytes padded)
    header_payload = struct.pack('<I I', fw_size, fw_version)
    frame = make_frame(BL_HEADER, header_payload)
    print('Sending BL_HEADER...')
    ok, fid = send_and_wait_ack(ser, frame)
    print('Header send result:', ok, 'resp id=', hex(fid) if fid else fid)

    # Send BL_START_UPDATE to indicate we will start sending payloads
    start_frame = make_frame(BL_START_UPDATE, b'')
    print('Sending BL_START_UPDATE...')
    ok, fid = send_and_wait_ack(ser, start_frame)
    print('Start update result:', ok, 'resp id=', hex(fid) if fid else fid)

    # Send payloads in 16-byte chunks
    offset = 0
    sent = 0
    while offset < fw_size:
        chunk = data[offset:offset+PAYLOAD_LEN]
        frame = make_frame(BL_PAYLOAD, chunk)
        ok, fid = send_and_wait_ack(ser, frame)
        if not ok:
            print('Failed to send payload at offset', offset)
            break
        if fid == BL_NACK_FRAME:
            print('NACK received for chunk at', offset)
            break
        offset += PAYLOAD_LEN
        sent += len(chunk)
        print('Sent %d/%d bytes' % (sent, fw_size))
        time.sleep(0.01)

    # Send BL_UPDATE_DONE
    done_frame = make_frame(BL_UPDATE_DONE, b'')
    print('Sending BL_UPDATE_DONE...')
    ok, fid = send_and_wait_ack(ser, done_frame)
    print('Update done result:', ok, 'resp id=', hex(fid) if fid else fid)

    ser.close()


if __name__ == '__main__':
    main()
