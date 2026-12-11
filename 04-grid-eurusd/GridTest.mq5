//+------------------------------------------------------------------+
//| GridTest.mq5                                                     |
//| Навчальний радник для відео «Сітка в тестері MT5: 5 років EURUSD»|
//| ЛИШЕ ДЛЯ ТЕСТЕРА СТРАТЕГІЙ. Не є фінансовою порадою.             |
//| Правила зафіксовано до тесту: videos/04-grid-eurusd/TEST_PLAN.md |
//+------------------------------------------------------------------+
#property copyright   "Автоматизуй"
#property version     "1.00"
#property description "Сітка без стоп-лосса: доливка кожні N пунктів, закриття кошика від середньої ціни."
#property description "Працює лише в тестері стратегій."

#include <Trade\Trade.mqh>

//--- Вхідні параметри (фіксовані планом тесту, не оптимізуються)
input double InpStartLot          = 0.01;     // Лот першого ордера
input double InpLotMultiplier     = 1.0;      // Множник лота кожного наступного ордера
input int    InpGridStepPoints    = 300;      // Крок сітки, пунктів (300 = 30 піпсів)
input int    InpTakeProfitPoints  = 300;      // Тейк від середньої ціни кошика, пунктів
input int    InpMaxOrders         = 10;       // Ліміт ордерів у кошику
input ulong  InpMagic             = 20261211; // Магічний номер
input string InpTag               = "A";      // Мітка прогону для файлів
input bool   InpExportD1          = false;    // Записати денні бари 2021–2022 (для відео)

//--- Стан радника
CTrade   trade;
datetime g_lastBar   = 0;
int      g_fBaskets  = INVALID_HANDLE;
int      g_fEquity   = INVALID_HANDLE;
double   g_pip       = 0.0;

// поточний кошик
bool     g_active    = false;
int      g_dir       = 0;        // +1 купівля, -1 продаж
int      g_id        = 0;
datetime g_openTime  = 0;
double   g_firstPrice = 0.0;
double   g_lastPrice  = 0.0;
int      g_orders    = 0;
double   g_maxDist   = 0.0;      // піпси проти першого ордера
double   g_worstFloat = 0.0;     // найгірший незакритий збиток, $
double   g_worstPct  = 0.0;      // той самий збиток, % від балансу
datetime g_worstTime = 0;
long     g_posIds[];             // ідентифікатори позицій кошика
bool     g_marginLogged[];       // «маржі не вистачило» — раз на номер ордера
bool     g_closing   = false;

// стоп-аут
bool     g_soPending = false;
datetime g_soTime    = 0;
double   g_soLevel   = 0.0;
double   g_prevLevel = 0.0;      // рівень маржі на попередньому тіку
bool     g_stopped   = false;

// підсумок
int      g_baskets = 0, g_wins = 0, g_streak = 0, g_bestStreak = 0, g_streakBeforeSO = -1;
int      g_maxOrdersSeen = 0, g_marginRefusals = 0;
double   g_longestDays = 0.0;
int      g_longestId = 0;
double   g_worstAll = 0.0;
int      g_worstAllId = 0;

//+------------------------------------------------------------------+
int OnInit()
{
   // Запобіжник: на реальному чи демо-рахунку радник не запускається
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("GridTest працює лише в тестері стратегій. Зупинка.");
      return(INIT_FAILED);
   }
   if(InpStartLot <= 0.0 || InpLotMultiplier < 1.0 || InpGridStepPoints <= 0 ||
      InpTakeProfitPoints <= 0 || InpMaxOrders < 1)
   {
      Print("Некоректні вхідні параметри.");
      return(INIT_PARAMETERS_INCORRECT);
   }

   g_pip = _Point * ((_Digits == 3 || _Digits == 5) ? 10.0 : 1.0);
   trade.SetExpertMagicNumber(InpMagic);
   ArrayResize(g_marginLogged, InpMaxOrders + 1);

   WriteSpecs();

   // Сітка можлива лише на хеджинговому рахунку: інакше ордери зіллються в одну позицію
   if((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
   {
      Print("Рахунок не хеджинговий: сітку з окремих ордерів перевірити не можна. Зупинка.");
      return(INIT_FAILED);
   }

   g_fBaskets = FileOpen("grid_baskets_" + InpTag + ".csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ';');
   if(g_fBaskets != INVALID_HANDLE)
      FileWrite(g_fBaskets, "id", "dir", "open_time", "close_time", "orders", "total_lot",
                "max_dist_pips", "worst_float_usd", "worst_float_pct", "worst_time",
                "swap", "commission", "net", "reason");

   g_fEquity = FileOpen("equity_h1_" + InpTag + ".csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ';');
   if(g_fEquity != INVALID_HANDLE)
      FileWrite(g_fEquity, "time", "balance", "equity", "margin", "margin_level", "orders");

   return(INIT_SUCCEEDED);
}

//+------------------------------------------------------------------+
//| Специфікація рахунку й символу, таблиця лотів                    |
//+------------------------------------------------------------------+
void WriteSpecs()
{
   int f = FileOpen("grid_specs_" + InpTag + ".txt", FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(f == INVALID_HANDLE)
      return;

   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double m1 = 0.0, m10 = 0.0;
   bool ok1  = OrderCalcMargin(ORDER_TYPE_BUY, _Symbol, 0.01, ask, m1);
   bool ok10 = OrderCalcMargin(ORDER_TYPE_BUY, _Symbol, 0.10, ask, m10);

   FileWrite(f, "symbol=" + _Symbol);
   FileWrite(f, "digits=" + IntegerToString(_Digits) + " point=" + DoubleToString(_Point, 6) + " pip=" + DoubleToString(g_pip, 6));
   FileWrite(f, "margin_mode=" + EnumToString((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE)));
   FileWrite(f, "leverage=" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)));
   FileWrite(f, "so_mode=" + EnumToString((ENUM_ACCOUNT_STOPOUT_MODE)AccountInfoInteger(ACCOUNT_MARGIN_SO_MODE)));
   FileWrite(f, "so_call=" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_SO_CALL), 2));
   FileWrite(f, "so_so=" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_SO_SO), 2));
   FileWrite(f, "contract_size=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE), 2));
   FileWrite(f, "volume_min=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), 2) +
                " volume_step=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), 2) +
                " volume_max=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX), 2));
   FileWrite(f, "swap_mode=" + EnumToString((ENUM_SYMBOL_SWAP_MODE)SymbolInfoInteger(_Symbol, SYMBOL_SWAP_MODE)));
   FileWrite(f, "swap_long=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_SWAP_LONG), 4) +
                " swap_short=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_SWAP_SHORT), 4) +
                " swap_3days=" + EnumToString((ENUM_DAY_OF_WEEK)SymbolInfoInteger(_Symbol, SYMBOL_SWAP_ROLLOVER3DAYS)));
   FileWrite(f, "spread_float=" + IntegerToString(SymbolInfoInteger(_Symbol, SYMBOL_SPREAD_FLOAT)));
   FileWrite(f, "price_at_start=" + DoubleToString(ask, _Digits));
   FileWrite(f, "margin_0.01=" + (ok1 ? DoubleToString(m1, 2) : "error"));
   FileWrite(f, "margin_0.10=" + (ok10 ? DoubleToString(m10, 2) : "error"));

   // Таблиця лотів після округлення (розрахунок)
   double sum = 0.0;
   string row = "lots=";
   for(int n = 1; n <= InpMaxOrders; n++)
   {
      double lot = LotFor(n);
      sum += lot;
      row += DoubleToString(lot, 2) + (n < InpMaxOrders ? "," : "");
   }
   FileWrite(f, row);
   FileWrite(f, "lots_sum=" + DoubleToString(sum, 2));
   double mFull = 0.0;
   if(OrderCalcMargin(ORDER_TYPE_BUY, _Symbol, sum, ask, mFull))
      FileWrite(f, "margin_full_basket=" + DoubleToString(mFull, 2));
   FileClose(f);

   PrintFormat("GridTest %s: рахунок %s, лоти %s (сума %.2f), маржа 0.01=%.2f, 0.10=%.2f, стоп-аут %.1f",
               InpTag, EnumToString((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE)),
               row, sum, m1, m10, AccountInfoDouble(ACCOUNT_MARGIN_SO_SO));
}

//+------------------------------------------------------------------+
//| Лот n-го ордера: старт × множник^(n−1), округлення вниз          |
//+------------------------------------------------------------------+
double LotFor(int n)
{
   return(NormalizeLot(InpStartLot * MathPow(InpLotMultiplier, n - 1)));
}

double NormalizeLot(double lot)
{
   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double stepLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);

   lot = MathFloor(lot / stepLot + 1e-9) * stepLot;
   lot = MathMax(minLot, MathMin(maxLot, lot));

   int digits = (int)MathMax(0.0, MathRound(-MathLog10(stepLot)));
   return(NormalizeDouble(lot, digits));
}

//+------------------------------------------------------------------+
//| Позиції кошика: кількість, сумарний лот, середня ціна            |
//+------------------------------------------------------------------+
int BasketInfo(double &totalLot, double &avgPrice)
{
   int n = 0;
   double sumPV = 0.0;
   totalLot = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      double v = PositionGetDouble(POSITION_VOLUME);
      totalLot += v;
      sumPV    += v * PositionGetDouble(POSITION_PRICE_OPEN);
      RememberPosition(PositionGetInteger(POSITION_IDENTIFIER));
      n++;
   }
   avgPrice = (totalLot > 0.0) ? sumPV / totalLot : 0.0;
   return(n);
}

void RememberPosition(long id)
{
   int k = ArraySize(g_posIds);
   for(int i = 0; i < k; i++)
      if(g_posIds[i] == id) return;
   ArrayResize(g_posIds, k + 1);
   g_posIds[k] = id;
}

bool InBasket(long id)
{
   for(int i = ArraySize(g_posIds) - 1; i >= 0; i--)
      if(g_posIds[i] == id) return(true);
   return(false);
}

//+------------------------------------------------------------------+
//| Відкрити ордер кошика з перевіркою маржі                         |
//+------------------------------------------------------------------+
bool OpenOrder(int dir, int n)
{
   double lot   = LotFor(n);
   double price = dir > 0 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   ENUM_ORDER_TYPE type = dir > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;

   double margin = 0.0;
   if(!OrderCalcMargin(type, _Symbol, lot, price, margin) ||
      margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE))
   {
      if(n <= InpMaxOrders && !g_marginLogged[n])
      {
         PrintFormat("Кошик %d, ордер №%d (лот %.2f): маржі на наступний ордер не вистачило.", g_id, n, lot);
         g_marginLogged[n] = true;
         g_marginRefusals++;
      }
      return(false);
   }

   string cmt = StringFormat("grid %d #%d", g_id, n);
   bool ok = dir > 0 ? trade.Buy(lot, _Symbol, price, 0.0, 0.0, cmt)
                     : trade.Sell(lot, _Symbol, price, 0.0, 0.0, cmt);
   if(!ok)
   {
      PrintFormat("Не вдалося відкрити ордер: %u %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
      return(false);
   }
   g_lastPrice = trade.ResultPrice() > 0.0 ? trade.ResultPrice() : price;
   g_orders    = n;
   g_maxOrdersSeen = MathMax(g_maxOrdersSeen, n);
   return(true);
}

//+------------------------------------------------------------------+
//| Закрити всі позиції кошика                                       |
//+------------------------------------------------------------------+
void CloseBasketPositions()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         trade.PositionClose(t);
   }
}

//+------------------------------------------------------------------+
//| Записати кошик у CSV і оновити підсумок                          |
//| openFloat — незакритий результат позицій (лише для TestEnd)      |
//+------------------------------------------------------------------+
void FinalizeBasket(string reason, double openFloat)
{
   double profit = 0.0, swap = 0.0, comm = 0.0, lot = 0.0;
   if(HistorySelect(g_openTime - 1, TimeCurrent() + 1))
   {
      for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
      {
         ulong d = HistoryDealGetTicket(i);
         if(d == 0) continue;
         if(!InBasket(HistoryDealGetInteger(d, DEAL_POSITION_ID))) continue;
         profit += HistoryDealGetDouble(d, DEAL_PROFIT);
         swap   += HistoryDealGetDouble(d, DEAL_SWAP);
         comm   += HistoryDealGetDouble(d, DEAL_COMMISSION) + HistoryDealGetDouble(d, DEAL_FEE);
         if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN)
            lot += HistoryDealGetDouble(d, DEAL_VOLUME);
      }
   }
   double net = profit + swap + comm + openFloat;
   datetime closeTime = TimeCurrent();
   double days = (double)(closeTime - g_openTime) / 86400.0;

   if(g_fBaskets != INVALID_HANDLE)
      FileWrite(g_fBaskets, g_id, (g_dir > 0 ? "buy" : "sell"),
                TimeToString(g_openTime), TimeToString(closeTime), g_orders,
                DoubleToString(lot, 2), DoubleToString(g_maxDist, 1),
                DoubleToString(g_worstFloat, 2), DoubleToString(g_worstPct, 2),
                TimeToString(g_worstTime), DoubleToString(swap, 2), DoubleToString(comm, 2),
                DoubleToString(net, 2), reason);

   g_baskets++;
   if(reason == "StopOut")
      g_streakBeforeSO = g_streak;
   if(net > 0.0) { g_wins++; g_streak++; g_bestStreak = MathMax(g_bestStreak, g_streak); }
   else          g_streak = 0;
   if(days > g_longestDays) { g_longestDays = days; g_longestId = g_id; }
   if(g_worstFloat < g_worstAll) { g_worstAll = g_worstFloat; g_worstAllId = g_id; }

   g_active  = false;
   g_closing = false;
   ArrayResize(g_posIds, 0);
}

//+------------------------------------------------------------------+
//| Кожен тік                                                        |
//+------------------------------------------------------------------+
void OnTick()
{
   if(g_stopped)
      return;

   // Новий бар H1: рядок кривої еквіті
   datetime barTime = iTime(_Symbol, _Period, 0);
   bool newBar = (barTime != g_lastBar);
   double totalLot = 0.0, avg = 0.0;
   int n = BasketInfo(totalLot, avg);
   if(newBar)
   {
      g_lastBar = barTime;
      if(g_fEquity != INVALID_HANDLE)
         FileWrite(g_fEquity, TimeToString(barTime),
                   DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2),
                   DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2),
                   DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN), 2),
                   DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_LEVEL), 2), n);
   }

   // Стоп-аут: брокер (тестер) закрив позиції сам
   if(g_soPending && g_active)
   {
      if(n > 0)
      {
         CloseBasketPositions();      // решта позицій кошика — за ринком
         PrintFormat("Після стоп-ауту радник закрив решту позицій кошика: %d.", n);
         n = BasketInfo(totalLot, avg);
      }
      if(n == 0)
      {
         FinalizeBasket("StopOut", 0.0);
         PrintFormat("Стоп-аут %s, рівень маржі %.2f%%. Радник зупинено.", TimeToString(g_soTime), g_soLevel);
         g_stopped = true;
         ExpertRemove();
      }
      return;
   }

   if(g_active)
   {
      // Позиції зникли без нашого закриття: перевірити, чи це стоп-аут
      if(!g_closing && n == 0 && HasStopOutDeal())
      {
         FinalizeBasket("StopOut", 0.0);
         PrintFormat("Стоп-аут %s, рівень маржі %.2f%%. Радник зупинено.", TimeToString(g_soTime), g_soLevel);
         g_stopped = true;
         ExpertRemove();
         return;
      }

      // Кошик закривається (або закрився)
      if(g_closing || n == 0)
      {
         if(n > 0) { CloseBasketPositions(); n = BasketInfo(totalLot, avg); }
         if(n == 0) FinalizeBasket("TP", 0.0);
         g_prevLevel = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
         return;
      }

      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);

      // Відстань проти першого ордера і найгірший незакритий збиток
      double dist = (g_dir > 0 ? g_firstPrice - bid : ask - g_firstPrice) / g_pip;
      if(dist > g_maxDist) g_maxDist = dist;
      double balance = AccountInfoDouble(ACCOUNT_BALANCE);
      double fl = AccountInfoDouble(ACCOUNT_EQUITY) - balance;
      if(fl < g_worstFloat)
      {
         g_worstFloat = fl;
         g_worstPct   = balance > 0.0 ? fl / balance * 100.0 : 0.0;
         g_worstTime  = TimeCurrent();
      }

      // Закриття кошика: ціна дійшла до середньої + тейк
      double tp = InpTakeProfitPoints * _Point;
      if((g_dir > 0 && bid >= avg + tp) || (g_dir < 0 && ask <= avg - tp))
      {
         g_closing = true;
         CloseBasketPositions();
         n = BasketInfo(totalLot, avg);
         if(n == 0) FinalizeBasket("TP", 0.0);
      }
      // Новий ордер: ціна пройшла проти останнього ордера на крок
      else if(g_orders < InpMaxOrders)
      {
         double step = InpGridStepPoints * _Point;
         if((g_dir > 0 && ask <= g_lastPrice - step) || (g_dir < 0 && bid >= g_lastPrice + step))
            OpenOrder(g_dir, g_orders + 1);
      }
      g_prevLevel = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
      return;
   }

   // Кошика немає: вхід лише на новому барі, як у пілоті
   if(!newBar)
      return;
   int dir = (iClose(_Symbol, _Period, 1) > iOpen(_Symbol, _Period, 1)) ? 1 : -1;

   g_id++;
   g_dir        = dir;
   g_openTime   = TimeCurrent();
   g_orders     = 0;
   g_maxDist    = 0.0;
   g_worstFloat = 0.0;
   g_worstPct   = 0.0;
   g_worstTime  = g_openTime;
   ArrayResize(g_posIds, 0);
   ArrayInitialize(g_marginLogged, false);

   if(OpenOrder(dir, 1))
   {
      g_active     = true;
      g_firstPrice = g_lastPrice;
      BasketInfo(totalLot, avg);
   }
   else
      g_id--;
   g_prevLevel = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
}

//+------------------------------------------------------------------+
//| Запасна перевірка: чи є серед угод кошика закриття за стоп-аутом |
//+------------------------------------------------------------------+
bool HasStopOutDeal()
{
   if(!HistorySelect(g_openTime - 1, TimeCurrent() + 1))
      return(false);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
   {
      ulong d = HistoryDealGetTicket(i);
      if(d == 0) continue;
      if(!InBasket(HistoryDealGetInteger(d, DEAL_POSITION_ID))) continue;
      if(HistoryDealGetInteger(d, DEAL_REASON) == DEAL_REASON_SO)
      {
         g_soPending = true;
         g_soTime    = (datetime)HistoryDealGetInteger(d, DEAL_TIME);
         g_soLevel   = g_prevLevel;
         return(true);
      }
   }
   return(false);
}

//+------------------------------------------------------------------+
//| Стоп-аут: угода з причиною DEAL_REASON_SO                        |
//+------------------------------------------------------------------+
void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request,
                        const MqlTradeResult &result)
{
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD || g_soPending)
      return;
   if(!HistoryDealSelect(trans.deal))
      return;
   if(HistoryDealGetInteger(trans.deal, DEAL_REASON) != DEAL_REASON_SO)
      return;
   g_soPending = true;
   g_soTime    = (datetime)HistoryDealGetInteger(trans.deal, DEAL_TIME);
   g_soLevel   = g_prevLevel;
}

//+------------------------------------------------------------------+
//| Підсумок наприкінці тесту                                        |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   // Кошик, відкритий на кінець тесту
   if(g_active && !g_stopped)
   {
      double fl = 0.0;
      for(int i = PositionsTotal() - 1; i >= 0; i--)
      {
         ulong t = PositionGetTicket(i);
         if(t == 0) continue;
         if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
         if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
         // незакритий результат і своп відкритих позицій (у угодах їх ще немає)
         fl += PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      }
      FinalizeBasket(g_soPending ? "StopOut" : "TestEnd", fl);
   }

   if(InpExportD1)
      ExportD1();

   PrintFormat("Підсумок %s: баланс %.2f, кошиків %d, у плюс %d, найдовша серія в плюс %d, "
               "серія до стоп-ауту %d, найдовший кошик №%d (%.1f дн.), найгірший кошик №%d (%.2f $), "
               "макс. ордерів %d, відмов через маржу %d",
               InpTag, AccountInfoDouble(ACCOUNT_BALANCE), g_baskets, g_wins, g_bestStreak,
               g_streakBeforeSO, g_longestId, g_longestDays, g_worstAllId, g_worstAll,
               g_maxOrdersSeen, g_marginRefusals);

   if(g_fBaskets != INVALID_HANDLE) FileClose(g_fBaskets);
   if(g_fEquity  != INVALID_HANDLE) FileClose(g_fEquity);
}

//+------------------------------------------------------------------+
//| Денні бари 2021–2022 (для R0 у відео)                            |
//+------------------------------------------------------------------+
void ExportD1()
{
   MqlRates r[];
   int got = CopyRates(_Symbol, PERIOD_D1, D'2021.01.01', D'2022.12.31 23:59', r);
   int f = FileOpen("eurusd_d1_2021_2022.csv", FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ';');
   if(f == INVALID_HANDLE)
      return;
   FileWrite(f, "date", "open", "high", "low", "close");
   for(int i = 0; i < got; i++)
      FileWrite(f, TimeToString(r[i].time, TIME_DATE), DoubleToString(r[i].open, _Digits),
                DoubleToString(r[i].high, _Digits), DoubleToString(r[i].low, _Digits),
                DoubleToString(r[i].close, _Digits));
   FileClose(f);
   PrintFormat("Денних барів 2021–2022 записано: %d", got);
}
//+------------------------------------------------------------------+
