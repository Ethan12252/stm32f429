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

# 顯示介面：並口 vs. 串列

| 項目 | LTDC 並口（RGB） | SPI 串列（本實作） |
| :--- | :--- | :--- |
| 腳位數量 | 20 支以上 | 4 至 5 支 |
| 外部記憶體 | 通常需外接 SDRAM | 不需要（用內建 GRAM） |
| 更新幀率 | 60 FPS | 低至中（數 FPS） |
| 適用情境 | 複雜 GUI、動畫 | 狀態顯示、省腳位 MCU |

---

# 4-Wire SPI 與 DCX

- `SCK` / `MOSI`：同步串列時脈與資料（Mode 0）
- `CSX`：片選（Low 有效）
- `DCX`：切換指令（Low）與資料（High）

![h:290](spi_4line_timing.png)

---

# ILI9341 寫入流程

- 內建 GRAM，寫入後面板自動維持畫面
- 色彩格式：RGB565（每像素 2 bytes，MSB first）
- 繪圖三步驟：
  1. `0x2A`：設定 X 座標範圍（0 ~ 239）
  2. `0x2B`：設定 Y 座標範圍（0 ~ 319）
  3. `0x2C`：連續寫入像素資料

---

# 單幀資料量與傳輸時間

- 解析度：240 × 320，每像素 2 bytes
- 單幀資料量：153,600 bytes（1,228,800 bits）
- SPI5 時脈：4 MHz（16 MHz HSI `/4`）

### `1,228,800 bits / 4 MHz ≈ 307 ms`

每刷滿一張畫面約需 310 ms（約 3.2 FPS）

---

# 觀念回顧：I/O 傳輸機制

| 機制 | 資料搬運者 | CPU 狀態 | 適用資料量 |
| :--- | :--- | :--- | :--- |
| Polling | CPU | 持續忙等狀態旗標 | 極短、偶發 |
| Interrupt | CPU（於 ISR） | 每次事件進中斷 | 低頻、非同步 |
| DMA | DMA 控制器 | 僅設定與收完成中斷 | 大量連續資料 |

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

- 主迴圈（super-loop）同時執行三項工作：
  - `PG13` 綠燈（`LD3`）：每 50 ms 切換一次（10 Hz）
  - `PA0` 藍鍵（`B1`）：切換 Polling / DMA 模式
  - LCD 刷屏：連續循環 6 種全屏純色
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

# Polling 阻塞瓶頸

```c
static void spi5_write_byte(uint8_t b) {
    while ((SPI5->SR & SPI_SR_TXE) == 0U) {}
    *(volatile uint8_t *)&SPI5->DR = b;
}
```

- CPU 停在迴圈內逐 byte 等待 `TXE`
- 單幀阻塞約 310 ms，無法回到主迴圈
- 50 ms 心跳燈被迫拖慢至 ~310 ms，按鍵出現延遲

---

# DMA2 資料路徑

![w:1050](dma_data_path.png)

- CPU 設定來源、目的與長度後立刻返回
- `SPI5` 透過 `TXDMAEN` 觸發 DMA2 自動搬運，完成發 `TCIF4` 中斷

---

# 實作硬體限制與處理

- `NDTR` 暫存器為 16-bit（單次上限 65,535 筆）
  - 滿屏 153,600 bytes 拆成 10 段 × 15,360 bytes（32 列 `strip_buf`）
  - 於 `TCIF4` 中斷內自動啟動下一段
- CCM RAM（64 KB）未連接 DMA2，buffer 須置於主 SRAM
- 心跳燈放在 `main()` 主迴圈而非 `SysTick` 中斷，避免被中斷搶佔掩蓋阻塞

---

![bg contain](polling_vs_dma_timeline.png)

---

# 實測對比

| 觀察項目 | Polling（紅燈滅） | DMA（紅燈亮） |
| :--- | :--- | :--- |
| 單幀刷新時間 | ~310 ms | ~310 ms |
| 綠燈心跳（目標 50 ms） | 明顯變慢、頓挫 | 穩定 10 Hz 快閃 |
| 藍鍵切換反應 | 明顯延遲 | 即時切換 |
| 刷屏期間 CPU 佔用率 | ~100% | < 1% |

---

<!-- _class: lead -->

# 實機 Demo

- `LD4` 紅燈：模式指示（滅 = Polling，亮 = DMA）
- `LD3` 綠燈：50 ms 心跳閃爍節奏
- `B1` 藍鍵：切換模式與按鍵延遲感
- 實機錄影：[Google Drive](https://drive.google.com/file/d/1Pj_Q4n7dA3SQA1n7xFd0uYDPwDJIWbne/view?usp=drive_link)

---

# 總結

- SPI 驅動 LCD 省腳位且免 SDRAM，代價是單幀傳輸時間長（~310 ms）
- 傳輸瓶頸在 SPI 時脈，DMA 不會縮短單幀耗時
- DMA 的核心價值在釋放 CPU 佔用率（~100% → < 1%），維持系統並行與即時反應
