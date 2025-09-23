
# STM32F4 UART Bootloader  

A custom **UART-based bootloader** for the STM32F411 microcontroller. This project enables **firmware updates over UART** without using ST-Link, making it suitable for field-upgradable devices.  

The bootloader is implemented entirely from scratch in C using STM32 HAL, with support for **frame-based communication**, **CRC verification**, and **flash memory management**.  

##  Features  

- **Frame-based communication protocol**  
  - Start/End markers, Frame ID, Payload, CRC32  
  - Supports `BL_HEADER`, `BL_PAYLOAD`, `BL_UPDATE_DONE`, and `BL_STATUS_CHECK`  

- **Reliable firmware update process**  
  - Erases application flash sector(s) before programming  
  - Programs firmware in chunks received via UART  
  - CRC verification to ensure data integrity  

- **Application jump logic**  
  - Boots into user application at `0x08020000`  
  - Auto-jump to user app after 5s of inactivity in `STATE_IDLE`  

- **Acknowledgment mechanism**  
  - ACK and NACK frames are sent for every operation  
  - Prevents partial or corrupted firmware updates  

- **Bootloader configuration storage**  
  - Persists metadata (version, flags, etc.) in Flash Sector 4 (`0x08010000`)  
  - Provides `save_bootloader_config()` and `load_bootloader_config()`  

- **Flash utilities**  
  - Erase by sector or range (`erase_sector()`, `erase_sectors_for_user_app()`)  
  - Sector mapping utility `get_sector()`  


##  Bootloader Memory Layout  

| Region            | Flash Address Range          | Size     | Usage                 |
|-------------------|------------------------------|----------|-----------------------|
| Bootloader        | `0x08000000 – 0x0801FFFF`    | 128 KB   | Bootloader code       |
| Config / Metadata | `0x08010000` (Sector 4)      | 64 KB    | Config storage        |
| User Application  | `0x08020000 – 0x0807FFFF`    | 384 KB   | Application firmware  |

- **User app vector table** starts at `0x08020000`  
- **Reset Handler** fetched from `0x08020004`  
## Update Workflow  

1. **Idle State**  
   - Bootloader waits for frames via UART.  
   - If no activity within 5s, jumps to user app.  

2. **Start Update** (`BL_START_UPDATE`)  
   - Bootloader erases target flash sectors.  
   - Sends ACK to host.  

3. **Receive Payload** (`BL_PAYLOAD`)  
   - Writes received 16-byte chunks to flash at `0x08020000`.  
   - Each chunk verified with CRC before ACK.  

4. **Firmware Header** (`BL_HEADER`)  
   - Stores firmware metadata (e.g., version, size).  

5. **Update Done** (`BL_UPDATE_DONE`)  
   - Sends ACK.  
   - Immediately jumps to the newly programmed user application.  
## Frame Format 
  		---------------------------------------------
   		|-SOF-|-FRAME ID-|-LEN-|-DATA-|-CRC-|-EOF-|
        ---4------4---------2------N-----4-----4-----
- **SOF / EOF** → Frame delimiters  
- **Frame ID** → Command type (e.g., `BL_HEADER`, `BL_PAYLOAD`)  
- **LEN** → Payload length  
- **Payload** → Firmware chunk / metadata  
- **CRC32** → Data integrity check  

## Deployment
1. Flash the bootloader to STM32 (using ST-Link).  
2. Connect STM32 UART2 to host PC.  
3. Run host tool (Python script or PC utility) to send firmware frames.  
4. Bootloader receives and writes firmware to Flash.  
5. On `BL_UPDATE_DONE`, device boots into the new firmware.  



## Future Improvements 

- [ ] **Two-slot update (A/B firmware images)** → Keep old app as backup if new firmware fails.  
- [ ] **Encryption + Authentication** → Prevent unauthorized firmware uploads. 