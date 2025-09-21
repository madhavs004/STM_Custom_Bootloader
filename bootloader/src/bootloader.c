#include "bootloader.h"

#define USER_APPLICATION ((0x08020000) + 4)
#define CONFIG_FLASH_SECTOR   FLASH_SECTOR_4
#define CONFIG_FLASH_ADDRESS  0x08010000

uint8_t bytes_buff[sizeof(frame_format_t)] = {0};
frame_format_t receivedFrame;
static bool parse = false;
bootloader_state bootloader_current_state = STATE_IDLE
frame_format_t ackFrame;
frame_format_t nackFrame;
//volatile uint32_t *myHexWord = (volatile uint32_t *)SECTOR_6;

//prototypes
static void print(char *msg, ...);
static void jump_to_user_app(void);
void save_bootloader_config(bootloader_config_t *cfg);
bootloader_config_t* load_bootloader_config(void);
static void uart_send_data(uint8_t *data, uint16_t len);
static bool parse_frame(void);
void boootloader_USART2_callback(uint8_t data );
void bootloaderInit(void);
frame_format_t idle_state_func(void);
static void reset_recevied_frame(void);
static void set_bl_state(bootloader_state state);
static void sendFrame(frame_format_t *frame);


void bootloader_main(void){
	uint32_t curr_time = HAL_GetTick();	//current timestamp
	bootloader_state_functions[STATE_IDLE] = idle_state_func;
	bootloader_state_functions[STATE_START_UPDATE] = start_update_state_func;
	bootloader_state_functions[STATE_UPDATING] = updating_state_func;

	while(1){
		print("TIME : %d\r\n" , HAL_GetTick());
		if((HAL_GetTick()- curr_time) > 5000){
			jump_to_user_app();
		}
	}
}


//-------------------------------------------------------------------


void bootloaderInit(void)
{
	// create the ACK frame
	ackFrame.start_of_frame = BL_START_OF_FRAME;
	ackFrame.frame_id = BL_ACK_FRAME;
	ackFrame.payload_len = (uint16_t)65535;
	ackFrame.crc32 = 0xffffffff; // TODO:
	ackFrame.end_of_frame = BL_END_OF_FRAME;
	for (int i = 0; i < PAYLOAD_LEN; i++)
	{
		ackFrame.payload[i] = i;
	}

	// create the NACK frame
	nackFrame.start_of_frame = BL_START_OF_FRAME;
	nackFrame.frame_id = 0x45634AED;
	nackFrame.payload_len = (uint16_t)65535;
	nackFrame.crc32 = 0xffffffff; // TODO:
	nackFrame.end_of_frame = BL_END_OF_FRAME;
	for (int i = 0; i < PAYLOAD_LEN; i++)
	{
		nackFrame.payload[i] = i;
	}
}


//-------------------------------------------------------------------

frame_format_t idle_state_func(void)
{
	if (parse_frame())
	{

		switch (receivedFrame.frame_id)
		{
		case BL_START_UPDATE:
			set_bl_state(STATE_UPDATING);
			reset_recevied_frame();
			sendFrame(&ackFrame);
			break;

		// only states above are valid to switch out of idle state
		default:
			set_bl_state(STATE_IDLE);
			reset_recevied_frame();
		}
	}
	//return (frame_format_t)0;
	return ackFrame;
}

//---------------------------------------------------------------------------------------------

static void reset_recevied_frame(void)
{
	receivedFrame.start_of_frame = 0;
	receivedFrame.frame_id = 0;
	receivedFrame.payload_len = 0;
	receivedFrame.crc32 = 0;
	receivedFrame.end_of_frame = 0;
	for (int i = 0; i < 16; i++)
	{
		receivedFrame.payload[i] = 0;
	}
}


//---------------------------------------------------------------------------------------------

static void set_bl_state(bootloader_state state){
	bootloader_current_state = state ;
}

//---------------------------------------------------------------------------------------------

static void jump_to_user_app(void){
	void (* user_app_reset_handler)(void) = (void *)(*(uint32_t*) USER_APPLICATION);
	user_app_reset_handler();
}

//---------------------------------------------------------------------------------------------

static void print(char *msg, ...)
{
	char buff[250];
	va_list args;
	va_start(args, msg);
	vsprintf(buff, msg, args);

	for (int i = 0; i < strlen(buff); i++)
	{
		USART2->DR = buff[i];
		while (!(USART2->SR & USART_SR_TXE))
			;
	}

	while (!(USART2->SR & USART_SR_TC))
		;
}


//---------------------------------------------------------------------------------------------


uint32_t get_sector(uint32_t address)
{
    if (address < 0x08004000) return FLASH_SECTOR_0;   // 16 KB
    else if (address < 0x08008000) return FLASH_SECTOR_1; // 16 KB
    else if (address < 0x0800C000) return FLASH_SECTOR_2; // 16 KB
    else if (address < 0x08010000) return FLASH_SECTOR_3; // 16 KB
    else if (address < 0x08020000) return FLASH_SECTOR_4; // 64 KB
    else if (address < 0x08040000) return FLASH_SECTOR_5; // 128 KB
    else if (address < 0x08060000) return FLASH_SECTOR_6; // 128 KB
    else if (address < 0x08080000) return FLASH_SECTOR_7; // 128 KB
    // Add more if your MCU has more sectors
    return FLASH_SECTOR_7; // default fallback
}


//---------------------------------------------------------------------------------------------



void erase_sectors_for_user_app(uint32_t app_start_address, uint32_t app_size)
{
    uint32_t app_end_address = app_start_address + app_size;
    uint32_t first_sector = get_sector(app_start_address);
    uint32_t last_sector  = get_sector(app_end_address);
    uint32_t sector_error = 0;

    HAL_FLASH_Unlock();
    FLASH_EraseInitTypeDef eraseInit;
    eraseInit.TypeErase = FLASH_TYPEERASE_SECTORS;
    eraseInit.VoltageRange = FLASH_VOLTAGE_RANGE_3;

    for(uint32_t sector = first_sector; sector <= last_sector; sector++)
    {
        eraseInit.Sector = sector;
        eraseInit.NbSectors = 1;

        if (HAL_FLASHEx_Erase(&eraseInit, &sector_error) != HAL_OK)
        {
            print("ERROR: Erase failed at sector %d, err code: %lu\r\n", sector, sector_error);
            break;
        }
        else
        {
            print("Sector %d erased successfully\r\n", sector);
        }
    }

    HAL_FLASH_Lock();
}


//---------------------------------------------------------------------------------------------



void save_bootloader_config(bootloader_config_t *cfg)
{
    HAL_FLASH_Unlock();

    // Erase sector before writing
    FLASH_EraseInitTypeDef erase;
    uint32_t sector_error = 0;

    erase.TypeErase    = FLASH_TYPEERASE_SECTORS;
    erase.Sector       = CONFIG_FLASH_SECTOR;
    erase.NbSectors    = 1;
    erase.VoltageRange = FLASH_VOLTAGE_RANGE_3;

    if (HAL_FLASHEx_Erase(&erase, &sector_error) != HAL_OK) {
        // Handle erase error
    }

    // Write struct word by word (32-bit)
    uint32_t *data = (uint32_t *)cfg;
    uint32_t addr  = CONFIG_FLASH_ADDRESS;

    for (uint32_t i = 0; i < sizeof(bootloader_config_t)/4; i++) {
        HAL_FLASH_Program(FLASH_TYPEPROGRAM_WORD, addr, data[i]);
        addr += 4;
    }

    HAL_FLASH_Lock();
}


//---------------------------------------------------------------------------------------------



bootloader_config_t* load_bootloader_config(void)
{
    return (bootloader_config_t*)CONFIG_FLASH_ADDRESS;
}


//--------------------------------------------------------------------------------------------



static void uart_send_data(uint8_t *data, uint16_t len){
	for(int i=0; i<len ; i++){
		USART2->DR = data[i];
		while(!(USART2->SR & USART_SR_TXE));

	}
	while(!(USART2->SR & USART_SR_TC));
}



//--------------------------------------------------------------------------------------------

//Send the frame thru UART
static void sendFrame(frame_format_t *frame){
	uint8_t * temp = NULL;
	temp = (uint8_t *)frame;
	uart_send_data(temp, sizeof(frame));
}


//--------------------------------------------------------------------------------------------


void bootloader_USART2_callback(uint8_t data ){
	static uint8_t bytes_received_count = 0;

	//fill buffer until we have enough bytes to asseble a frame
	if(bytes_received_count <= sizeof(frame_format_t)){
		bytes_buff[bytes_received_count++] = data;
		if(bytes_received_count == sizeof(frame_format_t)){
			bytes_received_count = 0;
			parse = true ;
		}
	}
}



//--------------------------------------------------------------------------------------------


static bool parse_frame(void)
{
	// checks if we have a frame to parse
	if (parse)
	{
		parse = false;
		// assemble a frame from bytes_buff
		memcpy(&receivedFrame, bytes_buff, sizeof(frame_format_t));
		// clear bytes buffer
		memset(bytes_buff, 0, sizeof(frame_format_t));
		// the type of frame we get will dictate what the next state should be
		if (receivedFrame.start_of_frame == BL_START_OF_FRAME && receivedFrame.end_of_frame == BL_END_OF_FRAME)
		{
			// TODO: check CRC
			// if frame is valid
			return true;
		}
	}
	return false;
}
















