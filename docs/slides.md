---
marp: true
theme: default
paginate: true
size: 16:9
---

<!-- _class: lead -->
<!-- _paginate: false -->

# Polling vs. DMA 實測觀察
## 以 STM32F429 驅動 ILI9341 LCD 為例

Polling vs. DMA in Embedded I/O: A Case Study Driving ILI9341 LCD on STM32F429

---

# LCD 驅動 IC 如何顯示畫面（ILI9341）

![w:1050](ili9341_block.png)

- 內建 GRAM（RGB565，2 bytes/pixel），自動掃描顯示
- 繪圖流程：`0x2A`（X 範圍）→ `0x2B`（Y 範圍）→ `0x2C`（寫入像素）

---

# 怎麼跟螢幕通訊？並口 vs. 串列

| 項目 | LTDC 並口（RGB） | SPI 串列（本實作） |
| :--- | :--- | :--- |
| 腳位數量 | 20 支以上 | 4 至 5 支 |
| 外部記憶體 | 通常需外接 SDRAM | 不需要（用內建 GRAM） |
| 更新幀率 | 60 FPS | 低至中（數 FPS） |
| 適用情境 | 複雜 GUI、動畫 | 狀態顯示、省腳位 MCU |

---

# 什麼是 SPI？（Serial Peripheral Interface）

- 同步、全雙工串列介面（感測器 / Flash / 小螢幕）
<!-- 串列介面:在同一資料方向上，每次只傳輸 1 個位元、依序連續傳送資料的通訊介面 -->
- 核心訊號線：
  - `SCK`：同步時脈（Master 輸出）
  - `MOSI` / `MISO`：主出從入 / 主入從出
  - `CS`：片選（Low 有效）
- Shift Register 逐 bit 交換，8 clk = 1 byte（Mode 0：上升緣取樣）

---

# 4-Wire SPI 與 DCX

<!-- - `SCK` / `MOSI`：同步時脈與資料（Mode 0）
- `CSX`：片選（Low 有效） -->
- `DCX`：區分指令（Low）與資料（High）

![h:390](spi_4line_timing.png)

---

# 單幀資料量與傳輸時間

- 解析度：240 × 320，每像素 16bits (RGB565)
- 單 frame 資料量：1,228,800 bits
- SPI5 時脈：4 MHz（16 MHz HSI `/4`）

### `1,228,800 bits / 4 MHz ≈ 307 ms`

滿屏約 310 ms（約 3.2 FPS）

---

# 觀念回顧：I/O 傳輸機制

| 機制 | 資料搬運者 | CPU 狀態 | 適用場景 |
| :--- | :--- | :--- | :--- |
| Polling | CPU | 持續忙等旗標 | 極短、偶發 |
| Interrupt | CPU（進 ISR） | 每次事件進中斷 | 低頻、非同步 |
| DMA | DMA 控制器 | 僅設定與收完成中斷 | 大量連續資料 |

![h:340](io_mechanisms.png)

---

# 為什麼不用逐 byte 中斷？

- 4 MHz SPI：`2 µs / byte`（50 萬次/秒）
- 16 MHz CPU：`2 µs` = 32 cycles
- Cortex-M4 進出 ISR（push/pop 8 regs + 清旗標）≈ 20+ cycles
- 結果：ISR 開銷吃光 CPU，主程式同樣卡死
- DMA 解法：15,360 bytes → 1 次完成中斷

---

# DMA 原理與 Multi-AHB Bus Matrix

![h:240](dma_principle.png)

- Multi-AHB Bus Matrix：多 Master 並行存取不同 Slave
  - CPU：Flash 取指令、主迴圈變數
  - DMA2：SRAM → APB2 `SPI5->DR`
- 限制：僅 DMA2 可存取 APB2（選用 `DMA2 Stream 4, Ch 2`）

---

# 實驗平台

![bg right:50% contain](board_layout.png)

- `STM32F429I-DISCO`（免外接杜邦線）
- `STM32F429ZIT6`（16 MHz HSI）
- 板載 2.4 吋 ILI9341 LCD
- 軟體：Bare-metal C + CMSIS
- 腳位：`PF7`/`PF9`（SPI5）、`PC2`（CSX）、`PD13`（DCX）、`PC1`（陀螺儀 CS 維持 High）

---

# 實驗設計

- 主迴圈（super-loop）同時跑三件事：
  - `PG13` 綠燈（`LD3`）：每 50 ms 切換（10 Hz）
  - `PA0` 藍鍵（`B1`）：切換 Polling / DMA 模式
  - LCD 刷屏：循環 6 種全屏純色
- `PG14` 紅燈（`LD4`）：模式指示（滅 = Polling，亮 = DMA）

---

![bg contain](main_loop_flowchart.png)

---

# 主迴圈結構

```c
while (1) {
    if ((tick_ms - last_blink_ms) >= 50U) {
        last_blink_ms = tick_ms;
        led_green_toggle();
    }

    check_button_toggle_mode();

    if (!dma_busy) {
        if (use_dma) lcd_fill_dma_start(next_color());
        else         lcd_fill_polling(next_color());
    }
}
```

---

# 實作細節：GPIO 與 SPI5 配置

```c
/* 開啟 GPIO / DMA2 (AHB1) 與 SPI5 (APB2) 時脈 */
RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN | ... | RCC_AHB1ENR_DMA2EN;
RCC->APB2ENR |= RCC_APB2ENR_SPI5EN;

/* PF7/PF8/PF9 設為 AF5 (SPI5); PC1 陀螺儀 CS 拉 High 避衝突 */
GPIOC->BSRR = (1UL << 1);

/* Master, Mode 0, 8-bit, Software NSS, BR=/4 (4 MHz), Enable */
SPI5->CR1 = SPI_CR1_SSM | SPI_CR1_SSI | SPI_CR1_BR_0
          | SPI_CR1_MSTR | SPI_CR1_SPE;
```

- 純 CMSIS 暫存器操作（無 HAL），Flash 僅約 3.8 KB

---

# Polling 阻塞瓶頸

```c
static void spi5_write_byte(uint8_t b) {
    while ((SPI5->SR & SPI_SR_TXE) == 0U) {}
    *(volatile uint8_t *)&SPI5->DR = b;
}
```

- 逐 byte 忙等 `TXE`（32 cycles / byte）
- 單幀阻塞 ~310 ms（~492 萬 cycles）
- 50 ms 心跳燈拖慢至 ~310 ms，按鍵延遲

---

# DMA2 資料路徑

![w:1050](dma_data_path.png)

- CPU 設定來源、目的與長度後立刻返回
- `SPI5` 透過 `TXDMAEN` 觸發 DMA2 搬運，完成發 `TCIF4` 中斷

---

# 底層實作：DMA2 設定與中斷串接

```c
DMA2_Stream4->PAR  = (uint32_t)&SPI5->DR;
DMA2_Stream4->M0AR = (uint32_t)strip_buf;
DMA2_Stream4->NDTR = STRIP_BYTES; /* 15,360 bytes */
DMA2_Stream4->CR   = (2UL << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_MINC
                   | DMA_SxCR_DIR_0 | DMA_SxCR_TCIE | DMA_SxCR_EN;
```

- `SPI5->CR2 |= SPI_CR2_TXDMAEN`（硬體請求觸發）
- `TCIF4` ISR：遞減段數、啟動下一段
- 末段須等 `SPI_SR_BSY` 清零才拉高 `CSX`

---

# 實作硬體限制與處理

- `NDTR` 為 16-bit（上限 65,535 筆）
  - 153,600 bytes → 10 段 × 15,360 bytes（32 列 `strip_buf`）
- CCM RAM（64 KB）未接 DMA2 → buffer 放主 SRAM
- 心跳燈放 `main()` 而非 `SysTick` ISR → 真實反映主迴圈阻塞

---

<!-- _class: lead -->

# 實機 Demo

- `LD4` 紅燈：模式指示（滅 = Polling，亮 = DMA）
- `LD3` 綠燈：50 ms 心跳閃爍節奏
- `B1` 藍鍵：切換模式與按鍵延遲感
- 實機錄影：[Google Drive](https://drive.google.com/file/d/1Pj_Q4n7dA3SQA1n7xFd0uYDPwDJIWbne/view?usp=drive_link)

---

# 週期對照（`DWT->CYCCNT` 實測）

- 1 byte：`2 µs` = 32 cycles
- 1 幀（153,600 bytes）：308.5 ms = `4,936,104 cycles`
- Polling：`main()` 0 圈（卡死），錯過 6 次心跳
- DMA：純 DMA + 10 次 ISR = `661 cycles`（0.013%）
  - 含填色與指令 = `16,660 cycles`（0.34%），`main()` 跑 `114,978 圈`

---

# 實測對比

| 觀察項目 | Polling（紅燈滅） | DMA（紅燈亮） |
| :--- | :--- | :--- |
| 單幀刷新時間（`DWT`） | 308.51 ms（4,936,104 cycles） | 308.22 ms（4,931,588 cycles） |
| 刷屏時 `main()` 迴圈數 | 0 圈 | 114,978 圈 |
| 綠燈心跳（目標 50 ms） | 明顯變慢、頓挫 | 穩定 10 Hz 快閃 |
| 藍鍵切換反應 | 明顯延遲 | 即時切換 |
| 刷屏時 CPU 佔用率 | ~100% | 0.34%（純 DMA+ISR 0.013%） |

---

# 總結

- SPI 驅動 LCD：省腳位、免 SDRAM，但單幀耗時長（~310 ms）
- 瓶頸在 SPI 時脈，DMA 不加速單幀傳輸
- DMA 核心價值：釋放 CPU（~100% → 0.34%），維持系統並行
