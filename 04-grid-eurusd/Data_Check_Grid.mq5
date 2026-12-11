//+------------------------------------------------------------------+
//| Data_Check_Grid.mq5                                              |
//| Службовий радник для відео «Сітка»: перевірка історії.          |
//| Нічого не торгує. ЛИШЕ ДЛЯ ТЕСТЕРА СТРАТЕГІЙ.                    |
//| Запуск: тестер, символ EURUSD, ТФ M1, модель «OHLC на M1».         |
//+------------------------------------------------------------------+
#property copyright   "Автоматизуй"
#property version     "1.00"
#property description "Перевірка якості історії: покриття, пропуски, спред, специфікація."

input int InpGapHours = 3;   // Пропуск у робочі дні, годин

#define MAXSPREAD 5000       // верхня межа гістограми спреду, пунктів

datetime g_last = 0;         // час останнього врахованого бару
int      g_months[];         // хвилинних барів за місяцями (індекс = (рік-2000)*12 + місяць-1)
int      g_hist[][MAXSPREAD + 1]; // гістограма спреду за роками (індекс = рік-2000)
int      g_maxSpread[];
int      g_fileGaps = INVALID_HANDLE;
int      g_gaps = 0;

int OnInit()
{
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("Data_Check_Grid працює лише в тестері стратегій.");
      return(INIT_FAILED);
   }
   ArrayResize(g_months, 40 * 12); ArrayInitialize(g_months, 0);
   ArrayResize(g_hist, 40);        ArrayInitialize(g_hist, 0);
   ArrayResize(g_maxSpread, 40);   ArrayInitialize(g_maxSpread, 0);

   // Специфікація символу
   int f = FileOpen("grid_dc_specs.txt", FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(f != INVALID_HANDLE)
   {
      FileWrite(f, "symbol=" + _Symbol);
      FileWrite(f, "description=" + SymbolInfoString(_Symbol, SYMBOL_DESCRIPTION));
      FileWrite(f, "digits=" + IntegerToString(SymbolInfoInteger(_Symbol, SYMBOL_DIGITS)));
      FileWrite(f, "point=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_POINT), 8));
      FileWrite(f, "contract_size=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE), 2));
      FileWrite(f, "tick_size=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE), 8));
      FileWrite(f, "tick_value=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE), 8));
      FileWrite(f, "volume_min=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), 2));
      FileWrite(f, "volume_step=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), 2));
      FileWrite(f, "spread_float=" + IntegerToString(SymbolInfoInteger(_Symbol, SYMBOL_SPREAD_FLOAT)));
      FileWrite(f, "spread_current=" + IntegerToString(SymbolInfoInteger(_Symbol, SYMBOL_SPREAD)));
      FileWrite(f, "swap_mode=" + EnumToString((ENUM_SYMBOL_SWAP_MODE)SymbolInfoInteger(_Symbol, SYMBOL_SWAP_MODE)));
      FileWrite(f, "swap_long=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_SWAP_LONG), 4));
      FileWrite(f, "swap_short=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_SWAP_SHORT), 4));
      FileWrite(f, "swap_3days=" + EnumToString((ENUM_DAY_OF_WEEK)SymbolInfoInteger(_Symbol, SYMBOL_SWAP_ROLLOVER3DAYS)));
      FileWrite(f, "calc_mode=" + EnumToString((ENUM_SYMBOL_CALC_MODE)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_CALC_MODE)));
      double margin = 0.0, price = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(OrderCalcMargin(ORDER_TYPE_BUY, _Symbol, 0.01, price, margin))
         FileWrite(f, "margin_0.01_at_start=" + DoubleToString(margin, 2) + " (price " + DoubleToString(price, 5) + ")");
      FileWrite(f, "leverage=" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)));
      FileClose(f);
   }

   g_fileGaps = FileOpen("grid_dc_gaps.csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(g_fileGaps != INVALID_HANDLE)
      FileWrite(g_fileGaps, "from", "to", "hours");
   return(INIT_SUCCEEDED);
}

// Чи перетинає проміжок вихідні (суботу або неділю до вечора)
bool SpansWeekend(datetime a, datetime b)
{
   for(datetime t = a; t <= b; t += 3600)
   {
      MqlDateTime d; TimeToStruct(t, d);
      if(d.day_of_week == 6 || d.day_of_week == 0)
         return(true);
   }
   return(false);
}

void OnTick()
{
   MqlRates r[];
   if(CopyRates(_Symbol, PERIOD_M1, 1, 1, r) != 1)
      return;
   if(r[0].time == g_last)
      return;

   MqlDateTime d; TimeToStruct(r[0].time, d);
   int y = d.year - 2000;
   if(y >= 0 && y < 40)
   {
      g_months[y * 12 + d.mon - 1]++;
      int s = (int)MathMin(MathMax(r[0].spread, 0), MAXSPREAD);
      g_hist[y][s]++;
      if(r[0].spread > g_maxSpread[y]) g_maxSpread[y] = r[0].spread;
   }

   if(g_last > 0)
   {
      double hours = (double)(r[0].time - g_last) / 3600.0;
      if(hours > InpGapHours && !SpansWeekend(g_last, r[0].time) && g_fileGaps != INVALID_HANDLE)
      {
         FileWrite(g_fileGaps, TimeToString(g_last), TimeToString(r[0].time), DoubleToString(hours, 1));
         g_gaps++;
      }
   }
   g_last = r[0].time;
}

// Перцентиль з гістограми
int Pct(int y, double p)
{
   long total = 0;
   for(int s = 0; s <= MAXSPREAD; s++) total += g_hist[y][s];
   if(total == 0) return(-1);
   long need = (long)MathCeil(total * p), acc = 0;
   for(int s = 0; s <= MAXSPREAD; s++)
   {
      acc += g_hist[y][s];
      if(acc >= need) return(s);
   }
   return(MAXSPREAD);
}

void OnDeinit(const int reason)
{
   if(g_fileGaps != INVALID_HANDLE) FileClose(g_fileGaps);

   int f = FileOpen("grid_dc_months.csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(f != INVALID_HANDLE)
   {
      FileWrite(f, "month", "m1_bars");
      for(int i = 0; i < ArraySize(g_months); i++)
         if(g_months[i] > 0)
            FileWrite(f, StringFormat("%04d-%02d", 2000 + i / 12, i % 12 + 1), g_months[i]);
      FileClose(f);
   }

   f = FileOpen("grid_dc_spread.csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(f != INVALID_HANDLE)
   {
      FileWrite(f, "year", "bars", "median_points", "p95_points", "max_points");
      for(int y = 0; y < 40; y++)
      {
         long n = 0;
         for(int s = 0; s <= MAXSPREAD; s++) n += g_hist[y][s];
         if(n > 0)
            FileWrite(f, 2000 + y, n, Pct(y, 0.5), Pct(y, 0.95), g_maxSpread[y]);
      }
      FileClose(f);
   }
   PrintFormat("Data_Check: пропусків > %d год у робочі дні: %d", InpGapHours, g_gaps);
}
