#include <stdint.h>

#define RCC_BASE        0x40023800UL
#define RCC_AHB1ENR     (*(volatile uint32_t *)(RCC_BASE + 0x30UL))

#define GPIOG_BASE      0x40021800UL
#define GPIOG_MODER     (*(volatile uint32_t *)(GPIOG_BASE + 0x00UL))
#define GPIOG_BSRR      (*(volatile uint32_t *)(GPIOG_BASE + 0x18UL))

#define SYST_CSR        (*(volatile uint32_t *)0xE000E010UL)
#define SYST_RVR        (*(volatile uint32_t *)0xE000E014UL)
#define SYST_CVR        (*(volatile uint32_t *)0xE000E018UL)

#define LED_GREEN_PIN   13U  /* LD3 on PG13 */
#define LED_RED_PIN     14U  /* LD4 on PG14 */

static volatile uint32_t tick_ms = 0;

void SysTick_Handler(void) {
    tick_ms++;
}

static void delay_ms(uint32_t ms) {
    uint32_t start = tick_ms;
    while ((tick_ms - start) < ms) {
    }
}

int main(void) {
    /* Enable GPIOG clock (bit 6 in RCC_AHB1ENR) */
    RCC_AHB1ENR |= (1UL << 6);
    (void)RCC_AHB1ENR;

    /* Configure PG13 and PG14 as general purpose output (01) */
    GPIOG_MODER &= ~((3UL << (LED_GREEN_PIN * 2U)) | (3UL << (LED_RED_PIN * 2U)));
    GPIOG_MODER |=  ((1UL << (LED_GREEN_PIN * 2U)) | (1UL << (LED_RED_PIN * 2U)));

    /* Configure SysTick for 1 ms tick using default 16 MHz HSI clock */
    SYST_RVR = 16000UL - 1UL;
    SYST_CVR = 0UL;
    SYST_CSR = (1UL << 2) | (1UL << 1) | (1UL << 0); /* CLKSOURCE=CPU | TICKINT | ENABLE */

    while (1) {
        GPIOG_BSRR = (1UL << LED_GREEN_PIN) | (1UL << (LED_RED_PIN + 16U));
        delay_ms(500);

        GPIOG_BSRR = (1UL << (LED_GREEN_PIN + 16U)) | (1UL << LED_RED_PIN);
        delay_ms(500);
    }
}
