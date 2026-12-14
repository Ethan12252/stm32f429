#include "stm32f4xx.h"

/* ==================== Pin Definitions ==================== */
#define BTN_PIN         0U   /* PA0: User Button B1 (Active High) */
#define GYRO_CS_PIN     1U   /* PC1: L3GD20 CS (keep High) */
#define LCD_CSX_PIN     2U   /* PC2: ILI9341 CSX (Active Low) */
#define LCD_RDX_PIN     12U  /* PD12: ILI9341 RDX (keep High) */
#define LCD_DCX_PIN     13U  /* PD13: ILI9341 WRX/DCX (0=Cmd, 1=Data) */
#define LED_GREEN_PIN   13U  /* PG13: LD3 (Blink heartbeat) */
#define LED_RED_PIN     14U  /* PG14: LD4 (Mode: OFF=Polling, ON=DMA) */

/* ==================== LCD & Buffer Geometry ==================== */
#define LCD_WIDTH       240U
#define LCD_HEIGHT      320U
#define STRIP_ROWS      32U
#define STRIP_BYTES     (LCD_WIDTH * STRIP_ROWS * 2U) /* 15,360 bytes (< 65,535 DMA limit) */
#define STRIP_COUNT     (LCD_HEIGHT / STRIP_ROWS)     /* 10 chunks = 153,600 bytes */

/* ==================== Globals ==================== */
static volatile uint32_t tick_ms = 0;
static volatile uint8_t  dma_busy = 0;
static volatile uint32_t dma_chunks_left = 0;

typedef struct {
    uint32_t magic;
    uint32_t poll_cycles;
    uint32_t poll_ms;
    uint32_t dma_total_cycles;
    uint32_t dma_total_ms;
    uint32_t dma_start_fn_cycles;
    uint32_t dma_setup_only_cycles;
    uint32_t dma_isr_cycles;
    uint32_t dma_main_loops;
} BenchResults;

volatile BenchResults bench = {0};
static volatile uint8_t  bench_active = 0;
static volatile uint32_t dma_frame_t0_cyc = 0;
static volatile uint32_t dma_frame_t0_ms = 0;

/* Located in main SRAM (0x20000000), accessible by DMA2 */
static uint8_t strip_buf[STRIP_BYTES];

/* ==================== SysTick ==================== */
void SysTick_Handler(void) {
    tick_ms++;
}

static void delay_ms(uint32_t ms) {
    uint32_t start = tick_ms;
    while ((tick_ms - start) < ms) {
    }
}

/* ==================== GPIO Helpers ==================== */
static inline void lcd_cs_low(void)  { GPIOC->BSRR = (1UL << (LCD_CSX_PIN + 16U)); }
static inline void lcd_cs_high(void) { GPIOC->BSRR = (1UL << LCD_CSX_PIN); }
static inline void lcd_dc_cmd(void)  { GPIOD->BSRR = (1UL << (LCD_DCX_PIN + 16U)); }
static inline void lcd_dc_data(void) { GPIOD->BSRR = (1UL << LCD_DCX_PIN); }

static inline void led_green_toggle(void) {
    if (GPIOG->ODR & (1UL << LED_GREEN_PIN)) {
        GPIOG->BSRR = (1UL << (LED_GREEN_PIN + 16U));
    } else {
        GPIOG->BSRR = (1UL << LED_GREEN_PIN);
    }
}

static inline void led_red_set(uint8_t on) {
    if (on) {
        GPIOG->BSRR = (1UL << LED_RED_PIN);
    } else {
        GPIOG->BSRR = (1UL << (LED_RED_PIN + 16U));
    }
}

/* ==================== SPI5 Polling ==================== */
static void spi5_wait_idle(void) {
    while ((SPI5->SR & SPI_SR_TXE) == 0U) {
    }
    while ((SPI5->SR & SPI_SR_BSY) != 0U) {
    }
}

static void spi5_write_byte(uint8_t b) {
    while ((SPI5->SR & SPI_SR_TXE) == 0U) {
    }
    *(volatile uint8_t *)&SPI5->DR = b;
}

static void lcd_write_cmd(uint8_t cmd) {
    lcd_cs_low();
    lcd_dc_cmd();
    spi5_write_byte(cmd);
    spi5_wait_idle();
    lcd_cs_high();
}

static void lcd_write_data(const uint8_t *data, uint32_t len) {
    lcd_cs_low();
    lcd_dc_data();
    for (uint32_t i = 0; i < len; i++) {
        spi5_write_byte(data[i]);
    }
    spi5_wait_idle();
    lcd_cs_high();
}

/* ==================== ILI9341 Init & Window ==================== */
static void ili9341_init(void) {
    static const uint8_t pwr_b[]   = {0x00, 0xC1, 0x30};
    static const uint8_t pwr_seq[] = {0x64, 0x03, 0x12, 0x81};
    static const uint8_t drv_a[]   = {0x85, 0x00, 0x78};
    static const uint8_t pwr_a[]   = {0x39, 0x2C, 0x00, 0x34, 0x02};
    static const uint8_t pump[]    = {0x20};
    static const uint8_t drv_b[]   = {0x00, 0x00};
    static const uint8_t pwr1[]    = {0x23};
    static const uint8_t pwr2[]    = {0x10};
    static const uint8_t vcom1[]   = {0x3E, 0x28};
    static const uint8_t vcom2[]   = {0x86};
    static const uint8_t madctl[]  = {0x48}; /* Portrait, BGR */
    static const uint8_t pixfmt[]  = {0x55}; /* 16-bit RGB565 */
    static const uint8_t frmctr[]  = {0x00, 0x18};
    static const uint8_t dispfn[]  = {0x08, 0x82, 0x27};
    static const uint8_t en3g[]    = {0x00};
    static const uint8_t gamset[]  = {0x01};

    lcd_write_cmd(0x01); /* Software Reset */
    delay_ms(120);

    lcd_write_cmd(0x28); /* Display OFF */
    lcd_write_cmd(0xCF); lcd_write_data(pwr_b, sizeof(pwr_b));
    lcd_write_cmd(0xED); lcd_write_data(pwr_seq, sizeof(pwr_seq));
    lcd_write_cmd(0xE8); lcd_write_data(drv_a, sizeof(drv_a));
    lcd_write_cmd(0xCB); lcd_write_data(pwr_a, sizeof(pwr_a));
    lcd_write_cmd(0xF7); lcd_write_data(pump, sizeof(pump));
    lcd_write_cmd(0xEA); lcd_write_data(drv_b, sizeof(drv_b));
    lcd_write_cmd(0xC0); lcd_write_data(pwr1, sizeof(pwr1));
    lcd_write_cmd(0xC1); lcd_write_data(pwr2, sizeof(pwr2));
    lcd_write_cmd(0xC5); lcd_write_data(vcom1, sizeof(vcom1));
    lcd_write_cmd(0xC7); lcd_write_data(vcom2, sizeof(vcom2));
    lcd_write_cmd(0x36); lcd_write_data(madctl, sizeof(madctl));
    lcd_write_cmd(0x3A); lcd_write_data(pixfmt, sizeof(pixfmt));
    lcd_write_cmd(0xB1); lcd_write_data(frmctr, sizeof(frmctr));
    lcd_write_cmd(0xB6); lcd_write_data(dispfn, sizeof(dispfn));
    lcd_write_cmd(0xF2); lcd_write_data(en3g, sizeof(en3g));
    lcd_write_cmd(0x26); lcd_write_data(gamset, sizeof(gamset));

    lcd_write_cmd(0x11); /* Sleep Out */
    delay_ms(120);
    lcd_write_cmd(0x29); /* Display ON */
    delay_ms(20);
}

static void ili9341_set_full_window(void) {
    static const uint8_t col[] = {0x00, 0x00, 0x00, 0xEF}; /* 0..239 */
    static const uint8_t row[] = {0x00, 0x00, 0x01, 0x3F}; /* 0..319 */

    lcd_write_cmd(0x2A);
    lcd_write_data(col, sizeof(col));
    lcd_write_cmd(0x2B);
    lcd_write_data(row, sizeof(row));
}

static void prepare_strip_color(uint16_t rgb565) {
    uint8_t hi = (uint8_t)(rgb565 >> 8);
    uint8_t lo = (uint8_t)(rgb565 & 0xFFU);
    for (uint32_t i = 0; i < STRIP_BYTES; i += 2U) {
        strip_buf[i]     = hi;
        strip_buf[i + 1] = lo;
    }
}

/* ==================== Fill Screen: Polling ==================== */
static void lcd_fill_polling(uint16_t rgb565) {
    prepare_strip_color(rgb565);
    ili9341_set_full_window();

    lcd_cs_low();
    lcd_dc_cmd();
    spi5_write_byte(0x2C); /* Memory Write */
    spi5_wait_idle();

    lcd_dc_data();
    for (uint32_t chunk = 0; chunk < STRIP_COUNT; chunk++) {
        for (uint32_t i = 0; i < STRIP_BYTES; i++) {
            spi5_write_byte(strip_buf[i]);
        }
    }
    spi5_wait_idle();
    lcd_cs_high();
}

/* ==================== Fill Screen: DMA2 Stream 4 Ch 2 ==================== */
static void dma2_start_chunk(void) {
    DMA2_Stream4->CR &= ~DMA_SxCR_EN;
    while (DMA2_Stream4->CR & DMA_SxCR_EN) {
    }
    DMA2->HIFCR = DMA_HIFCR_CTCIF4 | DMA_HIFCR_CHTIF4 |
                  DMA_HIFCR_CTEIF4 | DMA_HIFCR_CDMEIF4 | DMA_HIFCR_CFEIF4;
    DMA2_Stream4->PAR  = (uint32_t)&SPI5->DR;
    DMA2_Stream4->M0AR = (uint32_t)strip_buf;
    DMA2_Stream4->NDTR = STRIP_BYTES;
    /* Channel 2 (SPI5_TX), Medium priority, Memory increment, Mem->Periph, TC IRQ, Enable */
    DMA2_Stream4->CR   = (2UL << DMA_SxCR_CHSEL_Pos) |
                         DMA_SxCR_PL_0 |
                         DMA_SxCR_MINC |
                         DMA_SxCR_DIR_0 |
                         DMA_SxCR_TCIE |
                         DMA_SxCR_EN;
}

static void lcd_fill_dma_start(uint16_t rgb565) {
    prepare_strip_color(rgb565);
    ili9341_set_full_window();

    lcd_cs_low();
    lcd_dc_cmd();
    spi5_write_byte(0x2C); /* Memory Write */
    spi5_wait_idle();

    lcd_dc_data();
    dma_busy = 1;
    dma_chunks_left = STRIP_COUNT;

    uint32_t t_setup = DWT->CYCCNT;
    SPI5->CR2 |= SPI_CR2_TXDMAEN;
    dma2_start_chunk();
    if (bench_active) {
        bench.dma_setup_only_cycles = DWT->CYCCNT - t_setup;
    }
}

void DMA2_Stream4_IRQHandler(void) {
    uint32_t t_isr = DWT->CYCCNT;
    if (DMA2->HISR & DMA_HISR_TCIF4) {
        DMA2->HIFCR = DMA_HIFCR_CTCIF4 | DMA_HIFCR_CHTIF4 |
                      DMA_HIFCR_CTEIF4 | DMA_HIFCR_CDMEIF4 | DMA_HIFCR_CFEIF4;
        if (dma_chunks_left > 1U) {
            dma_chunks_left--;
            dma2_start_chunk();
        } else {
            dma_chunks_left = 0;
            spi5_wait_idle();
            SPI5->CR2 &= ~SPI_CR2_TXDMAEN;
            lcd_cs_high();
            dma_busy = 0;
            if (bench_active) {
                bench.dma_isr_cycles += (DWT->CYCCNT - t_isr);
                bench.dma_total_cycles = DWT->CYCCNT - dma_frame_t0_cyc;
                bench.dma_total_ms = tick_ms - dma_frame_t0_ms;
                bench_active = 0;
                bench.magic = 0xBEEF4290UL;
                return;
            }
        }
    }
    if (bench_active) {
        bench.dma_isr_cycles += (DWT->CYCCNT - t_isr);
    }
}

/* ==================== Hardware Init ==================== */
static void hw_init(void) {
    /* Enable GPIOA, GPIOC, GPIOD, GPIOF, GPIOG, DMA2 clocks */
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN | RCC_AHB1ENR_GPIOCEN |
                    RCC_AHB1ENR_GPIODEN | RCC_AHB1ENR_GPIOFEN |
                    RCC_AHB1ENR_GPIOGEN | RCC_AHB1ENR_DMA2EN;
    /* Enable SPI5 clock (APB2) */
    RCC->APB2ENR |= RCC_APB2ENR_SPI5EN;
    (void)RCC->APB2ENR;

    /* PA0: Input (User Button B1, external pull-down on board) */
    GPIOA->MODER &= ~(3UL << (BTN_PIN * 2U));

    /* PC1 (Gyro CS), PC2 (LCD CSX): Output, default High */
    GPIOC->BSRR = (1UL << GYRO_CS_PIN) | (1UL << LCD_CSX_PIN);
    GPIOC->MODER &= ~((3UL << (GYRO_CS_PIN * 2U)) | (3UL << (LCD_CSX_PIN * 2U)));
    GPIOC->MODER |=  ((1UL << (GYRO_CS_PIN * 2U)) | (1UL << (LCD_CSX_PIN * 2U)));

    /* PD12 (RDX = High), PD13 (DCX): Output */
    GPIOD->BSRR = (1UL << LCD_RDX_PIN);
    GPIOD->MODER &= ~((3UL << (LCD_RDX_PIN * 2U)) | (3UL << (LCD_DCX_PIN * 2U)));
    GPIOD->MODER |=  ((1UL << (LCD_RDX_PIN * 2U)) | (1UL << (LCD_DCX_PIN * 2U)));

    /* PF7 (SPI5_SCK), PF8 (SPI5_MISO), PF9 (SPI5_MOSI): AF5, High Speed */
    GPIOF->MODER &= ~((3UL << 14) | (3UL << 16) | (3UL << 18));
    GPIOF->MODER |=  ((2UL << 14) | (2UL << 16) | (2UL << 18));
    GPIOF->OSPEEDR |= ((3UL << 14) | (3UL << 16) | (3UL << 18));
    GPIOF->AFR[0] &= ~(0xFUL << 28);
    GPIOF->AFR[0] |=  (5UL << 28);                /* PF7 -> AF5 */
    GPIOF->AFR[1] &= ~((0xFUL << 0) | (0xFUL << 4));
    GPIOF->AFR[1] |=  ((5UL << 0) | (5UL << 4));  /* PF8, PF9 -> AF5 */

    /* PG13 (LD3 Green), PG14 (LD4 Red): Output */
    GPIOG->MODER &= ~((3UL << (LED_GREEN_PIN * 2U)) | (3UL << (LED_RED_PIN * 2U)));
    GPIOG->MODER |=  ((1UL << (LED_GREEN_PIN * 2U)) | (1UL << (LED_RED_PIN * 2U)));

    /* SPI5: Master, Mode 0, 8-bit, SSM/SSI, BR=/4 (4 MHz @ 16 MHz HSI), SPE=1 */
    SPI5->CR1 = SPI_CR1_SSM | SPI_CR1_SSI | SPI_CR1_BR_0 | SPI_CR1_MSTR | SPI_CR1_SPE;

    /* Enable DMA2_Stream4 IRQ via CMSIS NVIC helper */
    NVIC_EnableIRQ(DMA2_Stream4_IRQn);

    /* SysTick: 1 ms tick @ 16 MHz HSI via CMSIS helper */
    SysTick_Config(16000UL);

    /* Enable DWT cycle counter for cycle-accurate benchmarking */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

/* ==================== Main ==================== */
int main(void) {
    static const uint16_t colors[] = {
        0xF800, /* Red */
        0x07E0, /* Green */
        0x001F, /* Blue */
        0xFFE0, /* Yellow */
        0x07FF, /* Cyan */
        0xF81F, /* Magenta */
    };
    const uint32_t num_colors = sizeof(colors) / sizeof(colors[0]);

    hw_init();
    ili9341_init();

    uint8_t  use_dma = 0;       /* Start in Polling mode (Red LED OFF) */
    uint8_t  btn_prev = 0;
    uint32_t last_btn_ms = 0;
    uint32_t last_blink_ms = 0;
    uint32_t color_idx = 0;
    uint8_t  bench_stage = 0;   /* 0: measure 1 Polling frame, 1: measure 1 DMA frame, 2: normal demo */

    led_red_set(use_dma);

    while (1) {
        /* 1. Heartbeat LED (PG13): supposed to blink every 50 ms (10 Hz) */
        if ((tick_ms - last_blink_ms) >= 50U) {
            last_blink_ms = tick_ms;
            led_green_toggle();
        }

        /* 2. User Button (PA0): toggle Polling vs DMA mode */
        uint8_t btn_now = (GPIOA->IDR & (1UL << BTN_PIN)) ? 1U : 0U;
        if (btn_now && !btn_prev && ((tick_ms - last_btn_ms) >= 200U)) {
            last_btn_ms = tick_ms;
            use_dma ^= 1U;
            led_red_set(use_dma);
        }
        btn_prev = btn_now;

        if (bench_stage == 1U && dma_busy) {
            bench.dma_main_loops++;
        } else if (bench_stage == 1U && !dma_busy && bench.magic == 0xBEEF4290UL) {
            bench_stage = 2U;
            use_dma = 0;
            led_red_set(use_dma);
        }

        /* 3. Continuous LCD full-screen refresh */
        if (!dma_busy) {
            uint16_t color = colors[color_idx];
            color_idx = (color_idx + 1U) % num_colors;

            if (bench_stage == 0U) {
                uint32_t t0_cyc = DWT->CYCCNT;
                uint32_t t0_ms = tick_ms;
                lcd_fill_polling(color);
                bench.poll_cycles = DWT->CYCCNT - t0_cyc;
                bench.poll_ms = tick_ms - t0_ms;

                /* Next frame: measure DMA */
                bench_stage = 1U;
                use_dma = 1U;
                led_red_set(use_dma);
                bench_active = 1U;
                dma_frame_t0_cyc = DWT->CYCCNT;
                dma_frame_t0_ms = tick_ms;
                lcd_fill_dma_start(colors[color_idx]);
                color_idx = (color_idx + 1U) % num_colors;
                bench.dma_start_fn_cycles = DWT->CYCCNT - dma_frame_t0_cyc;
            } else if (use_dma) {
                /* Non-blocking: DMA2 feeds SPI5 in background; main loop keeps blinking PG13! */
                lcd_fill_dma_start(color);
            } else {
                /* Blocking: CPU stalls ~310 ms per frame; PG13 blink visibly slows/stutters! */
                lcd_fill_polling(color);
            }
        }
    }
}
