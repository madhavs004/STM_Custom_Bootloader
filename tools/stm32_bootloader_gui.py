#!/usr/bin/env python3
"""
STM32F411 Custom Bootloader GUI
Firmware upload utility for custom bootloader protocol
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import serial
import serial.tools.list_ports
import struct
import threading
import time
import os
from datetime import datetime
from typing import Optional, Tuple
import queue

# Frame IDs from your bootloader
BL_START_OF_FRAME = 0x45444459  # EDDY
BL_END_OF_FRAME = 0x46414952    # FAIR
BL_HEADER = 0xFEEDEDDE
BL_STATUS_CHECK = 0x4B4B4B4B
BL_START_UPDATE = 0xBA5EBA11
BL_PAYLOAD = 0xDEADBEEF
BL_UPDATE_DONE = 0xDEADDADE
BL_ACK_FRAME = 0x45634AED
BL_NACK_FRAME = 0x43636AEA

PAYLOAD_LEN = 16
FRAME_SIZE = 34  # 4+4+2+16+4+4 bytes

class BootloaderFrame:
    """Class to handle frame creation and parsing"""
    
    @staticmethod
    def create_frame(frame_id: int, payload: bytes) -> bytes:
        """Create a frame according to the bootloader protocol"""
        # Ensure payload is exactly PAYLOAD_LEN bytes
        if len(payload) < PAYLOAD_LEN:
            payload = payload + b'\x00' * (PAYLOAD_LEN - len(payload))
        elif len(payload) > PAYLOAD_LEN:
            payload = payload[:PAYLOAD_LEN]
        
        # Pack the frame: <I=uint32, H=uint16, 16s=16 bytes
        frame = struct.pack('<I', BL_START_OF_FRAME)  # Start of frame
        frame += struct.pack('<I', frame_id)          # Frame ID
        frame += struct.pack('<H', PAYLOAD_LEN)       # Payload length
        frame += payload                              # Payload data
        frame += struct.pack('<I', 0)                 # CRC32 (0 since bootloader has CRC disabled)
        frame += struct.pack('<I', BL_END_OF_FRAME)   # End of frame
        
        return frame
    
    @staticmethod
    def parse_frame(data: bytes) -> Optional[Tuple[int, bytes]]:
        """Parse received frame data"""
        if len(data) != FRAME_SIZE:
            return None
        
        try:
            sof, frame_id, payload_len, payload, crc32, eof = struct.unpack('<IIH16sII', data)
            
            if sof == BL_START_OF_FRAME and eof == BL_END_OF_FRAME:
                return (frame_id, payload[:payload_len])
        except:
            return None
        
        return None

class FirmwareUploader:
    """Handles the firmware upload process"""
    
    def __init__(self, port: str, baudrate: int = 115200):
        self.port = port
        self.baudrate = baudrate
        self.serial_conn = None
        self.firmware_data = b''
        self.firmware_size = 0
        self.bytes_sent = 0
        self.upload_active = False
        self.debug_mode = False  # Add debug mode for troubleshooting
        
    def connect(self) -> bool:
        """Establish serial connection"""
        try:
            self.serial_conn = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=8,
                parity='N',
                stopbits=1,
                timeout=2,
                write_timeout=2,
                rtscts=False,  # Disable hardware flow control
                dsrdtr=False   # Disable DSR/DTR
            )
            # Clear any pending data
            self.serial_conn.reset_input_buffer()
            self.serial_conn.reset_output_buffer()
            return True
        except Exception as e:
            print(f"Connection error: {e}")
            return False
    
    def disconnect(self):
        """Close serial connection"""
        if self.serial_conn:
            self.serial_conn.close()
            self.serial_conn = None
    
    def send_frame(self, frame: bytes, timeout: float = 2.0, is_first_payload: bool = False) -> bool:
        """Send frame and wait for ACK/NACK"""
        if not self.serial_conn:
            return False
        
        try:
            # Use longer timeout for first payload (flash erase takes time)
            if is_first_payload:
                timeout = 10.0  # 10 seconds for flash erase operation
                
            # Clear input buffer
            self.serial_conn.reset_input_buffer()
            
            # Set timeout
            old_timeout = self.serial_conn.timeout
            self.serial_conn.timeout = timeout
            
            # Debug: print frame being sent
            if self.debug_mode:
                frame_id = struct.unpack('<I', frame[4:8])[0]
                print(f"Sending frame ID: 0x{frame_id:08X}, size: {len(frame)} bytes")
            
            # Send frame
            self.serial_conn.write(frame)
            self.serial_conn.flush()  # Ensure data is sent
            
            # Wait for response (ACK/NACK)
            response = self.serial_conn.read(FRAME_SIZE)
            
            # Restore original timeout
            self.serial_conn.timeout = old_timeout
            
            # Debug: print response
            if self.debug_mode:
                print(f"Response received: {len(response)} bytes")
                if len(response) > 0:
                    print(f"Response hex: {response[:20].hex()}")
            
            if len(response) == FRAME_SIZE:
                parsed = BootloaderFrame.parse_frame(response)
                if parsed:
                    frame_id, _ = parsed
                    if self.debug_mode:
                        print(f"Parsed frame ID: 0x{frame_id:08X}")
                    return frame_id == BL_ACK_FRAME
            elif len(response) > 0:
                # Check if we received any bootloader menu text
                try:
                    text = response.decode('ascii', errors='ignore')
                    if 'Bootloader Menu' in text or 'Primary' in text or 'Upload' in text:
                        print("WARNING: Bootloader is still in menu mode. Please select upload slot (3 or 4).")
                        return False
                except:
                    pass
            
            return False
            
        except Exception as e:
            print(f"Send frame error: {e}")
            return False
    
    def upload_firmware(self, firmware_path: str, version: int, progress_callback=None, log_callback=None):
        """Upload firmware to the bootloader"""
        self.upload_active = True
        
        try:
            # Read firmware file
            with open(firmware_path, 'rb') as f:
                self.firmware_data = f.read()
            
            self.firmware_size = len(self.firmware_data)
            self.bytes_sent = 0
            
            if log_callback:
                log_callback(f"Firmware size: {self.firmware_size} bytes")
            
            # Send START_UPDATE command
            if log_callback:
                log_callback("Sending START_UPDATE command...")
            
            frame = BootloaderFrame.create_frame(BL_START_UPDATE, b'')
            if not self.send_frame(frame, timeout=5.0):  # Give more time for bootloader to be ready
                if log_callback:
                    log_callback("ERROR: Failed to start update - ensure bootloader is in upload mode")
                return False
            
            if log_callback:
                log_callback("Update started successfully")
            
            # Send HEADER frame with firmware info
            if log_callback:
                log_callback("Sending firmware header...")
            
            header_data = struct.pack('<II', self.firmware_size, version) + b'\x00' * 8
            frame = BootloaderFrame.create_frame(BL_HEADER, header_data)
            if not self.send_frame(frame):
                if log_callback:
                    log_callback("ERROR: Failed to send header")
                return False
            
            if log_callback:
                log_callback("Header sent successfully")
            
            # Send firmware data in chunks
            if log_callback:
                log_callback("Uploading firmware...")
            
            chunk_num = 0
            first_payload = True  # Track if this is the first payload
            
            while self.bytes_sent < self.firmware_size and self.upload_active:
                # Get next chunk
                chunk = self.firmware_data[self.bytes_sent:self.bytes_sent + PAYLOAD_LEN]
                
                # Pad if necessary
                if len(chunk) < PAYLOAD_LEN:
                    chunk = chunk + b'\x00' * (PAYLOAD_LEN - len(chunk))
                
                # Send PAYLOAD frame
                frame = BootloaderFrame.create_frame(BL_PAYLOAD, chunk)
                
                retry_count = 0
                max_retries = 3
                success = False
                
                # Special handling for first payload (flash erase happens)
                if first_payload and log_callback:
                    log_callback("First payload - flash erase in progress (this may take several seconds)...")
                
                while retry_count < max_retries and not success:
                    # Use longer timeout for first payload due to flash erase
                    if self.send_frame(frame, is_first_payload=first_payload):
                        success = True
                        self.bytes_sent += min(PAYLOAD_LEN, self.firmware_size - self.bytes_sent)
                        chunk_num += 1
                        
                        if first_payload:
                            first_payload = False
                            if log_callback:
                                log_callback("Flash erase complete, continuing upload...")
                        
                        # Update progress
                        if progress_callback:
                            progress = (self.bytes_sent / self.firmware_size) * 100
                            progress_callback(progress, self.bytes_sent, self.firmware_size)
                        
                        if chunk_num % 10 == 0 and log_callback:
                            log_callback(f"Sent {self.bytes_sent}/{self.firmware_size} bytes")
                    else:
                        retry_count += 1
                        if log_callback:
                            if first_payload:
                                log_callback(f"Retry {retry_count}/{max_retries} - Flash may still be erasing...")
                            else:
                                log_callback(f"Retry {retry_count}/{max_retries} for chunk at offset {self.bytes_sent}")
                        time.sleep(0.5)  # Small delay between retries
                
                if not success:
                    if log_callback:
                        log_callback(f"ERROR: Failed to send chunk at offset {self.bytes_sent}")
                    return False
            
            if not self.upload_active:
                if log_callback:
                    log_callback("Upload cancelled by user")
                return False
            
            # Send UPDATE_DONE command
            if log_callback:
                log_callback("Finalizing update...")
            
            frame = BootloaderFrame.create_frame(BL_UPDATE_DONE, b'')
            if not self.send_frame(frame):
                if log_callback:
                    log_callback("ERROR: Failed to finalize update")
                return False
            
            if log_callback:
                log_callback("Firmware upload completed successfully!")
                log_callback("Bootloader will now jump to the new firmware.")
            
            return True
            
        except Exception as e:
            if log_callback:
                log_callback(f"ERROR: {str(e)}")
            return False
        finally:
            self.upload_active = False
    
    def cancel_upload(self):
        """Cancel ongoing upload"""
        self.upload_active = False

class BootloaderGUI:
    """Main GUI application"""
    
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("STM32F411 Bootloader GUI")
        self.root.geometry("800x600")
        
        # Configure style
        style = ttk.Style()
        style.theme_use('clam')
        
        self.uploader = None
        self.upload_thread = None
        self.log_queue = queue.Queue()
        
        self.setup_ui()
        self.refresh_ports()
        
        # Start log queue processor
        self.root.after(100, self.process_log_queue)
    
    def setup_ui(self):
        """Create the GUI layout"""
        
        # Main container
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Configure grid weights
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        
        # Connection Frame
        conn_frame = ttk.LabelFrame(main_frame, text="Connection Settings", padding="10")
        conn_frame.grid(row=0, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5)
        
        ttk.Label(conn_frame, text="Serial Port:").grid(row=0, column=0, sticky=tk.W, padx=5)
        self.port_combo = ttk.Combobox(conn_frame, width=20)
        self.port_combo.grid(row=0, column=1, padx=5)
        
        self.refresh_btn = ttk.Button(conn_frame, text="Refresh", command=self.refresh_ports)
        self.refresh_btn.grid(row=0, column=2, padx=5)
        
        ttk.Label(conn_frame, text="Baudrate:").grid(row=0, column=3, sticky=tk.W, padx=5)
        self.baud_combo = ttk.Combobox(conn_frame, width=15, values=["115200", "57600", "38400", "19200", "9600"])
        self.baud_combo.set("115200")
        self.baud_combo.grid(row=0, column=4, padx=5)
        
        # Firmware Frame
        fw_frame = ttk.LabelFrame(main_frame, text="Firmware Settings", padding="10")
        fw_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5)
        fw_frame.columnconfigure(1, weight=1)
        
        ttk.Label(fw_frame, text="Firmware File:").grid(row=0, column=0, sticky=tk.W, padx=5)
        self.file_entry = ttk.Entry(fw_frame)
        self.file_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=5)
        
        self.browse_btn = ttk.Button(fw_frame, text="Browse", command=self.browse_file)
        self.browse_btn.grid(row=0, column=2, padx=5)
        
        ttk.Label(fw_frame, text="Version (hex):").grid(row=1, column=0, sticky=tk.W, padx=5, pady=5)
        self.version_entry = ttk.Entry(fw_frame, width=20)
        self.version_entry.insert(0, "0x00000001")
        self.version_entry.grid(row=1, column=1, sticky=tk.W, padx=5, pady=5)
        
        ttk.Label(fw_frame, text="Target Slot:").grid(row=2, column=0, sticky=tk.W, padx=5, pady=5)
        self.slot_var = tk.StringVar(value="primary")
        slot_frame = ttk.Frame(fw_frame)
        slot_frame.grid(row=2, column=1, sticky=tk.W, padx=5, pady=5)
        ttk.Radiobutton(slot_frame, text="Primary (0x08020000)", variable=self.slot_var, value="primary").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(slot_frame, text="Secondary (0x08060000)", variable=self.slot_var, value="secondary").pack(side=tk.LEFT, padx=5)
        
        # Progress Frame
        prog_frame = ttk.LabelFrame(main_frame, text="Upload Progress", padding="10")
        prog_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5)
        prog_frame.columnconfigure(0, weight=1)
        
        self.progress_bar = ttk.Progressbar(prog_frame, mode='determinate')
        self.progress_bar.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=5, pady=5)
        
        self.progress_label = ttk.Label(prog_frame, text="Ready")
        self.progress_label.grid(row=1, column=0, padx=5)
        
        # Control Buttons
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=3, column=0, columnspan=2, pady=10)
        
        self.upload_btn = ttk.Button(btn_frame, text="Upload Firmware", command=self.start_upload, state=tk.NORMAL)
        self.upload_btn.pack(side=tk.LEFT, padx=5)
        
        self.cancel_btn = ttk.Button(btn_frame, text="Cancel", command=self.cancel_upload, state=tk.DISABLED)
        self.cancel_btn.pack(side=tk.LEFT, padx=5)
        
        # Log Frame
        log_frame = ttk.LabelFrame(main_frame, text="Log", padding="10")
        log_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), pady=5)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        main_frame.rowconfigure(4, weight=1)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, width=80, wrap=tk.WORD)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        button_frame = ttk.Frame(log_frame)
        button_frame.grid(row=1, column=0, pady=5)
        
        clear_log_btn = ttk.Button(button_frame, text="Clear Log", command=self.clear_log)
        clear_log_btn.pack(side=tk.LEFT, padx=5)
        
        # Add debug mode checkbox
        self.debug_var = tk.BooleanVar(value=False)
        debug_check = ttk.Checkbutton(button_frame, text="Debug Mode", variable=self.debug_var, 
                                      command=self.toggle_debug)
        debug_check.pack(side=tk.LEFT, padx=5)
    
    def refresh_ports(self):
        """Refresh available serial ports"""
        ports = [port.device for port in serial.tools.list_ports.comports()]
        self.port_combo['values'] = ports
        if ports:
            self.port_combo.set(ports[0])
        self.log("Refreshed serial ports")
    
    def browse_file(self):
        """Browse for firmware file"""
        filename = filedialog.askopenfilename(
            title="Select Firmware File",
            filetypes=[("Binary files", "*.bin"), ("All files", "*.*")]
        )
        if filename:
            self.file_entry.delete(0, tk.END)
            self.file_entry.insert(0, filename)
            file_size = os.path.getsize(filename)
            self.log(f"Selected file: {os.path.basename(filename)} ({file_size} bytes)")
    
    def log(self, message: str):
        """Add message to log queue"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(f"[{timestamp}] {message}")
    
    def process_log_queue(self):
        """Process messages from log queue"""
        try:
            while True:
                message = self.log_queue.get_nowait()
                self.log_text.insert(tk.END, message + "\n")
                self.log_text.see(tk.END)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self.process_log_queue)
    
    def clear_log(self):
        """Clear log text"""
        self.log_text.delete(1.0, tk.END)
    
    def toggle_debug(self):
        """Toggle debug mode"""
        if hasattr(self, 'uploader') and self.uploader:
            self.uploader.debug_mode = self.debug_var.get()
        self.log(f"Debug mode: {'ON' if self.debug_var.get() else 'OFF'}")
    
    def update_progress(self, percent: float, bytes_sent: int, total_bytes: int):
        """Update progress bar and label"""
        self.progress_bar['value'] = percent
        self.progress_label.config(text=f"{bytes_sent}/{total_bytes} bytes ({percent:.1f}%)")
    
    def start_upload(self):
        """Start firmware upload process"""
        # Validate inputs
        if not self.port_combo.get():
            messagebox.showerror("Error", "Please select a serial port")
            return
        
        if not self.file_entry.get():
            messagebox.showerror("Error", "Please select a firmware file")
            return
        
        if not os.path.exists(self.file_entry.get()):
            messagebox.showerror("Error", "Firmware file not found")
            return
        
        try:
            version_str = self.version_entry.get()
            if version_str.startswith("0x") or version_str.startswith("0X"):
                version = int(version_str, 16)
            else:
                version = int(version_str)
        except ValueError:
            messagebox.showerror("Error", "Invalid version number")
            return
        
        # Show instructions based on selected slot
        slot_msg = "3 (Primary)" if self.slot_var.get() == "primary" else "4 (Secondary)"
        instructions = f"""Please prepare the bootloader:

1. Reset your STM32 board
2. Within 20 seconds, press '{slot_msg}' in the bootloader menu
3. Click OK when you see "Upload mode active" message
4. The upload will begin automatically"""
        
        if not messagebox.askokcancel("Bootloader Instructions", instructions):
            return
        
        # Disable controls
        self.upload_btn.config(state=tk.DISABLED)
        self.cancel_btn.config(state=tk.NORMAL)
        self.browse_btn.config(state=tk.DISABLED)
        
        # Reset progress
        self.progress_bar['value'] = 0
        self.progress_label.config(text="Connecting...")
        
        # Start upload in separate thread
        self.upload_thread = threading.Thread(
            target=self.upload_thread_func,
            args=(self.port_combo.get(), int(self.baud_combo.get()), 
                  self.file_entry.get(), version)
        )
        self.upload_thread.daemon = True
        self.upload_thread.start()
    
    def upload_thread_func(self, port: str, baudrate: int, firmware_path: str, version: int):
        """Upload thread function"""
        try:
            self.log(f"Connecting to {port} at {baudrate} baud...")
            
            self.uploader = FirmwareUploader(port, baudrate)
            self.uploader.debug_mode = self.debug_var.get()  # Set debug mode
            
            if not self.uploader.connect():
                self.log("ERROR: Failed to connect to serial port")
                return
            
            self.log("Connected successfully")
            
            # Add small delay to ensure bootloader is ready
            time.sleep(0.5)
            
            # Start upload
            success = self.uploader.upload_firmware(
                firmware_path,
                version,
                progress_callback=lambda p, b, t: self.root.after(0, self.update_progress, p, b, t),
                log_callback=lambda msg: self.log_queue.put(msg)
            )
            ī
            if success:
                self.root.after(0, lambda: messagebox.showinfo("Success", "Firmware uploaded successfully!"))
            else:
                self.root.after(0, lambda: messagebox.showerror("Error", "Firmware upload failed. Check the log for details."))
            
        except Exception as e:
            self.log(f"ERROR: {str(e)}")
            self.root.after(0, lambda: messagebox.showerror("Error", str(e)))
        finally:
            if self.uploader:
                self.uploader.disconnect()
                self.uploader = None
            
            # Re-enable controls
            self.root.after(0, self.reset_controls)
    
    def cancel_upload(self):
        """Cancel ongoing upload"""
        if self.uploader:
            self.uploader.cancel_upload()
            self.log("Upload cancelled")
    
    def reset_controls(self):
        """Reset control states"""
        self.upload_btn.config(state=tk.NORMAL)
        self.cancel_btn.config(state=tk.DISABLED)
        self.browse_btn.config(state=tk.NORMAL)
        self.progress_label.config(text="Ready")
    
    def run(self):
        """Run the GUI application"""
        self.root.mainloop()

def main():
    """Main entry point"""
    app = BootloaderGUI()
    app.run()

if __name__ == "__main__":
    main()