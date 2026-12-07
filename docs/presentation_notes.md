# 嵌入式顯示子系統實務：STM32F429 SPI5 驅動 ILI9341 與 DMA 效能分析

> 本文為口頭報告的完整技術底稿（對應課程 *Embedded Computing System Design* Ch3-1、Ch4-1、Ch5），整理硬體架構、通訊協定、頻寬計算、實作細節、踩坑經驗與常見問題，方便從中擷取投影片與口述重點。

---

## 1. 專題背景與問題意識

在嵌入式系統中驅動一塊 240×320 彩色 TFT-LCD（ILI9341），常見有兩種介面選擇：

1. **LTDC RGB 並口介面**：高幀率、適合複雜 GUI 動畫，但需要佔用超過 20 支 GPIO 腳位，且通常要搭配外部 SDRAM 作為 framebuffer，硬體成本與配置複雜度高。
2. **純 SPI 串列介面**：僅需數支腳位（`SCK`、`MOSI`、`CSX`、`DCX`），直接寫入 LCD 驅動 IC 內建的顯示記憶體（GRAM），不需外接 SDRAM 即可維持畫面。

然而，採用純 SPI 傳輸整張彩色畫面時，資料量依然可觀（153.6 KB/幀）。這引出本專題的核心問題：

> **當 MCU 必須透過較慢的串列介面（SPI）搬運大量像素資料時，CPU 直接輪詢（Polling）會造成什麼系統瓶頸？如何透過 DMA（Direct Memory Access）釋放 CPU，讓系統維持即時並行能力？**

---

## 2. 硬體平台與腳位配置

### 2.1 開發板規格
- **開發板**：STM32F429 Discovery（`STM32F429I-DISCO`，板載 ST-LINK/V2，USB VID `0483` / PID `3748`）
  - 備註：`STM32F429I-DISCO`（ST-LINK/V2）未內建 Virtual COM Port（VCP）；較新版 `DISC1`（ST-LINK/V2-B，PID `374B`）才有。本實作完全免外接杜邦線，僅靠 1 條 Mini-USB 線供電與燒錄。
- **MCU**：`STM32F429ZIT6`（ARM Cortex-M4F，2 MB Flash、192 KB 主 SRAM + 64 KB CCM RAM）
- **板載 LCD**：2.4 吋 240×320 TFT-LCD，內建 **ILI9341** 驅動 IC
  - PCB 上已將 `IM[3:0]` 固定為 `0110`（4-wire 8-bit serial interface II），開機預設即可透過 SPI 直接對內部 GRAM 寫入像素。

### 2.2 系統架構圖

```mermaid
flowchart LR
    subgraph MCU["STM32F429ZIT6 (Cortex-M4, 16 MHz HSI)"]
        CPU["CPU Core<br/>初始化 / 按鍵 / LED 心跳"]
        SRAM["主 SRAM (0x20000000)<br/>strip_buf (15,360 bytes)"]
        DMA["DMA2 Stream 4 Ch 2<br/>Memory -> Peripheral"]
        SPI["SPI5 (APB2, 4 MHz)<br/>PF7 SCK / PF9 MOSI"]
        GPIO["GPIO 控制<br/>PC2 CSX / PD13 DCX / PC1 Gyro CS"]
        UI["PA0 按鍵 / PG13 綠燈 / PG14 紅燈"]
    end

    subgraph LCD["板載 2.4 吋 LCD (ILI9341)"]
        CTRL["指令解碼與介面控制"]
        GRAM["內建 GRAM<br/>240 x 320 x 16-bit (153.6 KB)"]
        PANEL["TFT-LCD 面板"]
    end

    CPU -->|"設定參數 / 啟動"| DMA
    DMA -->|"完成中斷 (TCIF4)"| CPU
    CPU -->|"Polling 直接寫入 / 下指令"| SPI
    CPU -->|"切換指令或資料 / 片選"| GPIO
    SRAM -->|"DMA 自動搬運"| DMA
    DMA -->|"寫入 SPI5->DR"| SPI
    SPI -->|"SCK / MOSI"| CTRL
    GPIO -->|"CSX / DCX"| CTRL
    CTRL -->|"寫入像素"| GRAM
    GRAM -->|"自動掃描顯示"| PANEL
```

### 2.3 腳位對應表（核對 UM1670）

| STM32F429 腳位 | 開發板訊號 | 設定方式 | 用途說明 |
| :--- | :--- | :--- | :--- |
| `PF7` | `SPI5_SCK` | AF5, High Speed | SPI5 時脈線 |
| `PF8` | `SPI5_MISO` | AF5, High Speed | SPI5 資料輸入（純寫入時未讀取） |
| `PF9` | `SPI5_MOSI` | AF5, High Speed | SPI5 資料輸出（送指令與像素） |
| `PC2` | `CSX` | GPIO Output | LCD 片選腳（Low 有效） |
| `PD13` | `WRX_DCX` | GPIO Output | 指令 / 資料切換腳（Low = Command，High = Data） |
| `PD12` | `RDX` | GPIO Output (High) | 讀取腳位（純寫入時固定維持 High） |
| `PC1` | `NCS_MEMS_SPI` | GPIO Output (High) | 板載陀螺儀 L3GD20 片選腳（與 SPI5 共線，必須拉 High 避免干擾） |
| `PA0` | User Button (`B1`) | GPIO Input | 切換 Polling / DMA 模式（板載外部下拉，按下為 High） |
| `PG13` | User LED (`LD3` 綠) | GPIO Output | 主迴圈 50 ms 心跳燈，用來直觀觀察 CPU 是否被阻塞 |
| `PG14` | User LED (`LD4` 紅) | GPIO Output | 模式指示燈（滅 = Polling，亮 = DMA） |

---

## 3. SPI 介面與 ILI9341 驅動原理

### 3.1 4-Wire SPI 與 `DCX` 腳位
標準 SPI 包含 `SCK`、`MOSI`、`MISO`、`CS` 四條線。ILI9341 的 4-wire 8-bit 串列介面額外引入 `DCX`（Data/Command Select）腳位：
- `DCX = Low`：SPI 送出的 byte 被解讀為**暫存器指令**（例如 `0x2A`、`0x2C`）。
- `DCX = High`：SPI 送出的 byte 被解讀為**指令參數**或**像素資料**。
- SPI 時序採用 **Mode 0**（`CPOL = 0, CPHA = 0`），資料在時脈上升緣取樣。

### 3.2 GRAM 與 RGB565 色彩格式
ILI9341 內部自帶 GRAM（Graphics RAM），大小為 $240 \times 320 \times 18\text{-bit}$。本實作將 Pixel Format（`0x3A`）設為 `0x55`（**16-bit RGB565**）：
- 每個像素佔 2 bytes：`RRRRR GGGGGG BBBBB`（Red 5-bit、Green 6-bit、Blue 5-bit）。
- 滿屏像素總資料量：
  $$240 \times 320 \times 2\text{ bytes} = 153{,}600\text{ bytes} = 1{,}228{,}800\text{ bits}$$
- **位元組順序（Endianness）注意**：Cortex-M4 為 little-endian，但 ILI9341 在 8-bit SPI 模式下預期先收到高位元組（MSB first）。因此在填入 `strip_buf` 時需拆為 `hi = color >> 8`、`lo = color & 0xFF` 依序擺放。

### 3.3 顯示控制流程
1. **開機初始化（`ili9341_init()`）**：送出 Software Reset（`0x01`）等待 120 ms，設定電源控制、VCOM、掃描方向（`0x36` MADCTL = `0x48`）、色彩格式（`0x3A` = `0x55`），最後送出 Sleep Out（`0x11`）與 Display ON（`0x29`）。
2. **繪圖三步驟**：
   - `0x2A`（Column Address Set）：設定 X 範圍 `0..239`（`0x0000` ~ `0x00EF`）。
   - `0x2B`（Page Address Set）：設定 Y 範圍 `0..319`（`0x0000` ~ `0x013F`）。
   - `0x2C`（Memory Write）：宣告後續連續傳送的資料全部依序寫入 GRAM，直到寫滿範圍或 `CSX` 拉高。

---

## 4. 頻寬計算與時序分析（對應 Ch5）

本實作使用 STM32F429 預設的 **16 MHz HSI** 內部時脈（不開 PLL，時序單純且穩定），`SPI5` 掛載於 `APB2`（16 MHz）：

| SPI5 分頻設定 | `f_SCK` | 單幀理論時間（1,228,800 bits） | 理論最大 FPS | 備註 |
| :--- | :--- | :--- | :--- | :--- |
| `BR = /2` | 8 MHz | 153.6 ms | 6.51 FPS | 符合 ILI9341 規格上限（10 MHz） |
| `BR = /4`（本實作採用） | **4 MHz** | **307.2 ms** | **3.25 FPS** | 單幀約 0.31 秒，方便肉眼觀察刷屏與 LED 卡頓 |
| `BR = /8` | 2 MHz | 614.4 ms | 1.63 FPS | 過慢但卡頓感最強 |

### 理論值與實測值的差異來源
實際單幀耗時會略高於 307.2 ms（約 310–320 ms），主要來自：
1. `prepare_strip_color()` 在 CPU 端填充 15,360 bytes 緩衝區（16 MHz 下約 2–3 ms）。
2. 送出 `0x2A`、`0x2B`、`0x2C` 指令與等待 `SPI_SR_BSY` 清零的微小開銷。
3. DMA 模式中每 15,360 bytes 觸發一次中斷並重裝下一段（共 10 次，總開銷僅數十微秒，幾乎可忽略）。

---

## 5. Polling 瓶頸分析（對應 Ch3-1）

### 5.1 Polling 運作方式
在 Polling 模式下，CPU 執行緊密迴圈，反覆檢查 `SPI5->SR` 的 `TXE`（Transmit Buffer Empty）旗標，每空出 1 byte 就寫入 `SPI5->DR`：

```c
static void spi5_write_byte(uint8_t b) {
    while ((SPI5->SR & SPI_SR_TXE) == 0U) {
        /* CPU 在這裡空轉等待 SPI 硬體把上一個 byte 送完 */
    }
    *(volatile uint8_t *)&SPI5->DR = b;
}
```

### 5.2 為什麼 Polling 會卡死整個系統？
- 在 4 MHz SPI 下，送出 1 byte 需要 $8 / 4\text{ MHz} = 2\ \mu\text{s}$，對 16 MHz CPU 而言相當於 32 個時脈週期。
- 送完 153,600 bytes 需要 ~310 ms，這段時間內 `lcd_fill_polling()` 不會返回，**CPU 100% 困在忙等（busy-wait）迴圈裡**。
- 在典型的嵌入式 super-loop（`while (1)` 主迴圈）中，其他週期性任務完全被餓死：
  - 預期每 50 ms 切換一次（10 Hz）的 `PG13` 心跳燈，被迫拖慢到每 ~310 ms 才切一次（約 1.6 Hz），肉眼看起來明顯卡頓。
  - `PA0` 按鍵偵測也必須等整張畫面刷完才會被讀到，操作上會感覺按鍵「延遲半拍」甚至漏按。

### 5.3 核心觀念釐清：DMA 不是讓 SPI 變快，而是釋放 CPU
這是最容易被誤解的一點：
- **單幀刷新時間（ms）**：Polling 與 DMA **幾乎相同**（都在 ~310 ms 左右），因為真正的速度瓶頸是 4 MHz 的 SPI 匯流排頻寬，不是 16 MHz 的 CPU。
- **真正差距在 CPU 佔用率與並行能力**：
  - Polling：刷屏期間 CPU 佔用率 **~100%**，無法執行主迴圈其他工作。
  - DMA：CPU 只需花數微秒設定暫存器並啟動 DMA2，接著就能立刻回到主迴圈執行 LED 心跳、按鍵掃描或其他演算法；搬運期間 CPU 佔用率 **< 1%**。

---

## 6. DMA 架構與實作關鍵細節（對應 Ch4-1）

### 6.1 STM32F429 DMA2 硬體路徑
STM32F429 具備多層 AHB 匯流排矩陣（Multi-AHB Bus Matrix），允許 CPU 與 DMA 控制器同時存取不同 slave，避免互相卡死。
- 根據 Reference Manual（RM0090）DMA2 request mapping，`SPI5_TX` 對應 **DMA2 Stream 4, Channel 2**（或 Stream 6, Channel 7）。
- 資料流方向為 **Memory-to-Peripheral**：`SRAM (strip_buf) → DMA2 Stream 4 → SPI5->DR`。
- 啟用 `SPI5->CR2` 的 `TXDMAEN` 後，每當 `SPI5` 發出 TXE 硬體請求，DMA2 就自動從 SRAM 搬 1 byte 進 `SPI5->DR`，全程不經過 CPU。

### 6.2 實作中遇到的三個硬體限制與設計取捨

1. **DMA 單次傳輸上限 65,535 筆（`NDTR` 為 16-bit 暫存器）**
   - 滿屏需要傳送 153,600 bytes，遠超過 `DMA2_Stream4->NDTR` 的最大值 65,535（即使改為 16-bit 寬度仍有 76,800 筆，依然超限）。
   - **解法**：使用 32 列的條狀緩衝區 `strip_buf[240 * 32 * 2]`（15,360 bytes，僅佔約 8% SRAM），一張畫面切為 10 段。每段搬完觸發 `DMA2_Stream4_IRQHandler`（`TCIF4` 中斷），在 ISR 中自動啟動下一段，第 10 段完成後關閉 `TXDMAEN`、拉高 `CSX` 並清除 `dma_busy`。

2. **SRAM vs. CCM RAM 的匯流排限制**
   - STM32F429 雖然有 64 KB CCM RAM（`0x10000000`），但 CCM RAM 僅連接 Cortex-M4 的 D-bus，**DMA 控制器無法存取**。
   - 因此 `strip_buf` 必須配置在主 SRAM（`0x20000000`，共 192 KB）中。

3. **為什麼 LED 心跳燈要放在 `main()` 主迴圈而非 `SysTick` 中斷？**
   - `SysTick_Handler` 只負責遞增 `tick_ms++`（1 ms 一次），不直接切 LED。
   - 若把 LED 切換寫在 `SysTick` 中斷裡，即使 Polling 卡住主程式，中斷仍會搶佔 CPU 讓 LED 照常閃爍，就看不出 Polling 阻塞主執行緒的現象。放在主迴圈內才能真實反映 super-loop 任務被阻塞的狀況。

---

## 7. 程式碼結構與 CMSIS 實作摘要

專案位於 `C:\Users\user\Projects\stm32f429\stm32f429_lcd_dma\`，使用 `arm-none-eabi-gcc` + CMake/Ninja 建置，搭配 ST 官方 **CMSIS** 標頭檔（`stm32f4xx.h` / `stm32f429xx.h`），暫存器操作風格與 Keil MDK 一致（Flash 僅佔 ~3.8 KB）。

### 7.1 簡化版主迴圈（Polling vs. DMA 對照）

```c
while (1) {
    /* 任務 A：背景心跳燈，預期每 50 ms 切換一次 (10 Hz) */
    if ((tick_ms - last_blink_ms) >= 50U) {
        last_blink_ms = tick_ms;
        led_green_toggle();
    }

    /* 任務 B：按鍵切換模式 (PA0) */
    check_button_toggle_mode();

    /* 任務 C：全螢幕連續刷新 */
    if (!dma_busy) {
        uint16_t color = colors[color_idx];
        color_idx = (color_idx + 1U) % num_colors;

        if (use_dma) {
            /* 非阻塞：啟動 DMA2 後立刻返回，主迴圈繼續跑任務 A & B */
            lcd_fill_dma_start(color);
        } else {
            /* 阻塞：CPU 卡在這裡 ~310 ms，任務 A & B 全部停擺 */
            lcd_fill_polling(color);
        }
    }
}
```

### 7.2 DMA2 分段啟動與中斷串接核心

```c
static void dma2_start_chunk(void) {
    DMA2_Stream4->CR &= ~DMA_SxCR_EN;
    while (DMA2_Stream4->CR & DMA_SxCR_EN) {}

    DMA2->HIFCR        = DMA_HIFCR_CTCIF4 | DMA_HIFCR_CHTIF4 |
                         DMA_HIFCR_CTEIF4 | DMA_HIFCR_CDMEIF4 | DMA_HIFCR_CFEIF4;
    DMA2_Stream4->PAR  = (uint32_t)&SPI5->DR;
    DMA2_Stream4->M0AR = (uint32_t)strip_buf;
    DMA2_Stream4->NDTR = STRIP_BYTES; /* 15,360 bytes */
    DMA2_Stream4->CR   = (2UL << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_PL_0 |
                         DMA_SxCR_MINC | DMA_SxCR_DIR_0 | DMA_SxCR_TCIE | DMA_SxCR_EN;
}

void DMA2_Stream4_IRQHandler(void) {
    if (DMA2->HISR & DMA_HISR_TCIF4) {
        DMA2->HIFCR = DMA_HIFCR_CTCIF4 | DMA_HIFCR_CHTIF4 |
                      DMA_HIFCR_CTEIF4 | DMA_HIFCR_CDMEIF4 | DMA_HIFCR_CFEIF4;
        if (dma_chunks_left > 1U) {
            dma_chunks_left--;
            dma2_start_chunk();         /* 串接下一段 */
        } else {
            dma_chunks_left = 0;
            spi5_wait_idle();
            SPI5->CR2 &= ~SPI_CR2_TXDMAEN;
            lcd_cs_high();
            dma_busy = 0;               /* 通知主迴圈整張畫面完成 */
        }
    }
}
```

---

## 8. Demo 觀察重點與架構取捨

### 8.1 實機 / 錄影觀察對比

| 觀察項目 | Polling 模式（紅燈 `LD4` 滅） | DMA 模式（紅燈 `LD4` 亮） |
| :--- | :--- | :--- |
| LCD 換色速度 | 約 310 ms / 幀（約 3.2 FPS） | 約 310 ms / 幀（約 3.2 FPS） |
| 綠燈 `LD3` 心跳（預期 50 ms） | 被刷屏打斷，明顯變慢、頓挫（~310 ms 才切一次） | 穩定流暢的高頻快閃（每 50 ms 切換，10 Hz） |
| 藍色按鍵 `PA0` 反應 | 需稍微按住等刷完該幀才有反應 | 按下幾乎立即切換 |
| CPU 刷屏期間狀態 | 100% 忙等於 `SPI5->SR` | 幾乎完全空閒，可並行處理其他任務 |

### 8.2 顯示介面架構取捨總結

| 比較維度 | 純 SPI（本實作） | LTDC RGB 並口 |
| :--- | :--- | :--- |
| 所需 GPIO 腳位 | 少（4–5 支） | 多（20+ 支） |
| 外部 SDRAM 需求 | 不需要（靠 ILI9341 內建 GRAM） | 通常需要（存放完整 framebuffer） |
| 最大更新幀率 | 低–中（數 FPS ~ 十餘 FPS） | 高（60 FPS） |
| 適用場景 | 儀表板、狀態監控、工業小螢幕、低腳位 MCU | 複雜圖形介面、影片播放、流暢觸控動畫 |

---

## 9. 可能的 Q&A 準備

1. **Q：為什麼不直接用 SPI TXE 中斷（Interrupt-driven I/O），而要用 DMA？**
   - A：在 4 MHz SPI 下每 2 µs 就送完 1 byte，若每 byte 都進一次中斷，每秒要觸發 50 萬次 ISR；16 MHz CPU 光是進出中斷的 context save/restore（每次數十個週期）就會把 CPU 吃光。DMA 把 15,360 次資料搬運合併成 1 次中斷，大幅降低中斷頻率與開銷。
2. **Q：為什麼切換成 DMA 後，螢幕刷新的速度看起來沒有變快？**
   - A：因為瓶頸在 SPI 匯流排時脈（4 MHz，受限於串列頻寬與 ILI9341 最大寫入規格 10 MHz），而不是 CPU 餵資料的速度。DMA 改善的是 CPU 利用率與系統即時反應能力（concurrency），不是拉高 SPI 時脈。
3. **Q：為什麼只用 16 MHz HSI 而不開到 180 MHz？**
   - A：就算 CPU 開到 180 MHz，ILI9341 SPI 寫入規格上限仍是 10 MHz，刷屏瓶頸仍在 SPI 匯流排。用 16 MHz HSI 配 `/4`（4 MHz）既符合 datasheet 規格，又能讓單幀約 310 ms 的阻塞現象在 Demo 中清楚呈現。
4. **Q：如果要同時畫動態文字或圖形，strip buffer 怎麼擴充？**
   - A：可以採用 **Double Buffering（乒乓緩衝）**：配置兩塊 strip buffer（例如 `buf_a`、`buf_b`），當 DMA 正在送 `buf_a` 到 LCD 時，CPU 同時在背景把下一段 32 列的圖形渲染進 `buf_b`，達成真正的 CPU 繪圖與 SPI 傳輸管線化（pipelining）。
