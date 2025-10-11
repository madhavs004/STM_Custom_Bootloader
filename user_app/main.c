/*
 * Minimal user application for STM32F411 that prints "Hello World" over USART2.
 *
 * Instructions: Create a new STM32CubeIDE project for STM32F411CEU6 and
 * replace the generated `main.c` with this file (or paste the UART init
 * and print logic into your project's main). Ensure USART2 is configured
 * for PA2(TX)/PA3(RX) and the system clock is initialized.
 */

#include "stm32f4xx_hal.h"

UART_HandleTypeDef huart2;

void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_USART2_UART_Init(void);

int main(void)
{
    HAL_Init();
    SystemClock_Config();
    MX_GPIO_Init();
    MX_USART2_UART_Init();

    const char *msg = "Hello World from user app!\r\n";

    while (1)
    {
        HAL_UART_Transmit(&huart2, (uint8_t*)msg, strlen(msg), HAL_MAX_DELAY);
        HAL_Delay(1000);
    }
}

/* Minimal UART2 init for PA2/PA3, 115200 8N1 */
static void MX_USART2_UART_Init(void)
{
    huart2.Instance = USART2;
    huart2.Init.BaudRate = 115200;
    huart2.Init.WordLength = UART_WORDLENGTH_8B;
    huart2.Init.StopBits = UART_STOPBITS_1;
    huart2.Init.Parity = UART_PARITY_NONE;
    huart2.Init.Mode = UART_MODE_TX_RX;
    huart2.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart2.Init.OverSampling = UART_OVERSAMPLING_16;
    HAL_UART_Init(&huart2);
}

/* Basic GPIO init to ensure PA2/PA3 are configured by CubeMX normally.
   If you paste only the UART init into your project, CubeMX will already
   configure the GPIOs. */
static void MX_GPIO_Init(void)
{
    __HAL_RCC_GPIOA_CLK_ENABLE();

    GPIO_InitTypeDef GPIO_InitStruct = {0};
    /* PA2 TX */
    GPIO_InitStruct.Pin = GPIO_PIN_2;
    GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Pull = GPIO_NOPULL;
    GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
    GPIO_InitStruct.Alternate = GPIO_AF7_USART2;
    HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

    /* PA3 RX */
    GPIO_InitStruct.Pin = GPIO_PIN_3;
    GPIO_InitStruct.Mode = GPIO_MODE_INPUT;
    HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);
}

/* Placeholder SystemClock_Config - replace with CubeMX generated one in your project */
void SystemClock_Config(void)
{
    /* In the generated project CubeMX will create a proper clock config.
       This placeholder prevents link errors if you paste everything into
       a project that already has a SystemClock_Config. */
}
