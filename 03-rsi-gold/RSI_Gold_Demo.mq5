//+------------------------------------------------------------------+
//| RSI_Gold_Demo.mq5                                                |
//| Навчальний радник для відео «RSI на золоті: 5 років тесту».      |
//| ЛИШЕ ДЛЯ ТЕСТЕРА СТРАТЕГІЙ. Не є фінансовою порадою.             |
//| Правила зафіксовано до тесту: videos/03-rsi-gold/TEST_PLAN.md    |
//+------------------------------------------------------------------+
#property copyright   "Автоматизуй"
#property version     "1.00"
#property description "RSI(14) 30/70: правило А (розворот), Б (+SL/TP 2xATR), Buy & Hold."
#property description "Працює лише в тестері стратегій."

#include <Trade\Trade.mqh>

enum ENUM_RULE
{
   RULE_A    = 0, // А: класика 30/70, без стопів
   RULE_B    = 1, // Б: те саме + SL/TP за ATR
   RULE_HOLD = 2  // Buy & Hold
};

//--- Вхідні параметри (фіксовані планом тесту, не оптимізуються)
input ENUM_RULE InpMode    = RULE_A;   // Правило
input double    InpLot     = 0.01;     // Обсяг, лотів
input int       InpRsi     = 14;       // Період RSI
input double    InpLow     = 30.0;     // Рівень перепроданості
input double    InpHigh    = 70.0;     // Рівень перекупленості
input int       InpAtr     = 14;       // Період ATR
input double    InpSlAtr   = 2.0;      // Стоп-лос, × ATR (лише правило Б)
input double    InpTpAtr   = 2.0;      // Тейк-профіт, × ATR (лише правило Б)
input string    InpTag     = "run";    // Мітка прогону для файлу еквіті
input ulong     InpMagic   = 20261204; // Магічний номер

CTrade   trade;
int      hRsi = INVALID_HANDLE, hAtr = INVALID_HANDLE;
datetime g_lastBar = 0;
int      g_file = INVALID_HANDLE;

int OnInit()
{
   // Запобіжник: на реальному чи демо-рахунку радник не запускається
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("RSI_Gold_Demo працює лише в тестері стратегій. Зупинка.");
      return(INIT_FAILED);
   }
   if(InpLot <= 0.0 || InpRsi < 2 || InpAtr < 1 || InpLow >= InpHigh || InpSlAtr <= 0.0 || InpTpAtr <= 0.0)
      return(INIT_PARAMETERS_INCORRECT);

   hRsi = iRSI(_Symbol, _Period, InpRsi, PRICE_CLOSE);
   hAtr = iATR(_Symbol, _Period, InpAtr);
   if(hRsi == INVALID_HANDLE || hAtr == INVALID_HANDLE)
      return(INIT_FAILED);

   trade.SetExpertMagicNumber(InpMagic);

   // Крива еквіті: один рядок на кожен новий бар
   g_file = FileOpen("rsi_gold_equity_" + InpTag + ".csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(g_file != INVALID_HANDLE)
      FileWrite(g_file, "time", "close", "balance", "equity", "position");
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   if(g_file != INVALID_HANDLE) FileClose(g_file);
}

// Напрям відкритої позиції радника: +1 купівля, -1 продаж, 0 немає
int PositionDir()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      return(PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? 1 : -1);
   }
   return(0);
}

void CloseAll()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         trade.PositionClose(t);
   }
}

void Open(int dir, double atr)
{
   double price = dir > 0 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double sl = 0.0, tp = 0.0;
   if(InpMode == RULE_B)
   {
      sl = NormalizeDouble(price - dir * InpSlAtr * atr, _Digits);
      tp = NormalizeDouble(price + dir * InpTpAtr * atr, _Digits);
   }
   if(dir > 0) trade.Buy(InpLot, _Symbol, 0.0, sl, tp, "RSI buy");
   else        trade.Sell(InpLot, _Symbol, 0.0, sl, tp, "RSI sell");
}

void OnTick()
{
   // Рішення — раз на новий бар, лише за закритими барами
   datetime barTime = iTime(_Symbol, _Period, 0);
   if(barTime == g_lastBar)
      return;
   g_lastBar = barTime;

   int pos = PositionDir();
   if(g_file != INVALID_HANDLE)
      FileWrite(g_file, TimeToString(barTime), DoubleToString(iClose(_Symbol, _Period, 1), _Digits),
                DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2),
                DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2), pos);

   if(InpMode == RULE_HOLD)
   {
      static bool bought = false;
      if(!bought && trade.Buy(InpLot, _Symbol, 0.0, 0.0, 0.0, "Buy and Hold"))
         bought = true;
      return;
   }

   double rsi[2], atr[1];
   if(CopyBuffer(hRsi, 0, 1, 2, rsi) != 2 || CopyBuffer(hAtr, 0, 1, 1, atr) != 1)
      return;
   // rsi[0] — бар [2], rsi[1] — бар [1]
   int signal = 0;
   if(rsi[0] < InpLow  && rsi[1] >= InpLow)  signal = 1;
   if(rsi[0] > InpHigh && rsi[1] <= InpHigh) signal = -1;
   if(signal == 0 || signal == pos)
      return;

   if(pos != 0)
      CloseAll();          // протилежний сигнал: закриття й розворот
   Open(signal, atr[0]);
}
