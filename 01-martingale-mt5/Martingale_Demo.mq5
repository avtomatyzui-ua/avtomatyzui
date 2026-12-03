//+------------------------------------------------------------------+
//| Martingale_Demo.mq5                                              |
//| Навчальний радник для відео «Мартингейл у тестері MT5».          |
//| ЛИШЕ ДЛЯ ТЕСТЕРА СТРАТЕГІЙ. Не є фінансовою порадою.             |
//+------------------------------------------------------------------+
#property copyright   "Автоматизуй"
#property version     "1.00"
#property description "Демонстрація мартингейлу: подвоєння лота після збитку."
#property description "Працює лише в тестері стратегій."

#include <Trade\Trade.mqh>

//--- Вхідні параметри
input double InpStartLot   = 0.01;     // Стартовий лот
input double InpMultiplier = 2.0;      // Множник лота після збитку (1.0 = фіксований лот)
input int    InpMaxSteps   = 8;        // Ліміт кроків у серії (потім скидання до старту)
input int    InpStopPoints = 300;      // Стоп-лос і тейк-профіт, у пунктах
input ulong  InpMagic      = 20261203; // Магічний номер угод радника

//--- Стан радника
CTrade   trade;
int      g_step         = 0;   // поточний крок серії (0 = стартовий лот)
ulong    g_lastDeal     = 0;   // остання врахована закрита угода
datetime g_lastBar      = 0;   // час останнього обробленого бару
int      g_maxStepSeen  = 0;   // найглибший крок за весь тест
double   g_maxLotSeen   = 0.0; // найбільший відкритий лот
int      g_seriesLost   = 0;   // скільки серій дійшли до ліміту кроків

//+------------------------------------------------------------------+
//| Запуск радника                                                   |
//+------------------------------------------------------------------+
int OnInit()
{
   // Запобіжник: на реальному чи демо-рахунку радник не запускається
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("Martingale_Demo працює лише в тестері стратегій. Зупинка.");
      return(INIT_FAILED);
   }

   if(InpStartLot <= 0.0 || InpMultiplier < 1.0 || InpMaxSteps < 1 || InpStopPoints <= 0)
   {
      Print("Некоректні вхідні параметри.");
      return(INIT_PARAMETERS_INCORRECT);
   }

   trade.SetExpertMagicNumber(InpMagic);
   return(INIT_SUCCEEDED);
}

//+------------------------------------------------------------------+
//| Кожен тік                                                        |
//+------------------------------------------------------------------+
void OnTick()
{
   // Рішення приймаємо раз на новий бар
   datetime barTime = iTime(_Symbol, _Period, 0);
   if(barTime == g_lastBar)
      return;
   g_lastBar = barTime;

   // Поки угода відкрита — чекаємо, доки її закриє стоп або тейк
   if(HasOpenPosition())
      return;

   // Результат останньої закритої угоди визначає наступний крок
   UpdateStep();

   // Розмір лота: стартовий × множник у степені кроку
   double lot = NormalizeLot(InpStartLot * MathPow(InpMultiplier, g_step));

   // Напрямок — за попередньою свічкою: зелена — купуємо, інакше — продаємо
   bool   isBuy = (iClose(_Symbol, _Period, 1) > iOpen(_Symbol, _Period, 1));
   double price = isBuy ? SymbolInfoDouble(_Symbol, SYMBOL_ASK)
                        : SymbolInfoDouble(_Symbol, SYMBOL_BID);

   // Чи вистачає вільних коштів на такий лот?
   double margin = 0.0;
   ENUM_ORDER_TYPE type = isBuy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!OrderCalcMargin(type, _Symbol, lot, price, margin) ||
      margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE))
   {
      PrintFormat("Угода серії №%d: лот %.2f — коштів не вистачає. Депозит не витримав серію.",
                  g_step + 1, lot);
      ExpertRemove();
      return;
   }

   // Стоп і тейк однакові
   double dist = InpStopPoints * _Point;
   double sl   = NormalizeDouble(isBuy ? price - dist : price + dist, _Digits);
   double tp   = NormalizeDouble(isBuy ? price + dist : price - dist, _Digits);

   bool ok = isBuy ? trade.Buy(lot, _Symbol, price, sl, tp, "martingale step " + (string)g_step)
                   : trade.Sell(lot, _Symbol, price, sl, tp, "martingale step " + (string)g_step);
   if(!ok)
   {
      PrintFormat("Не вдалося відкрити угоду: %u %s",
                  trade.ResultRetcode(), trade.ResultRetcodeDescription());
      return;
   }

   g_maxStepSeen = MathMax(g_maxStepSeen, g_step);
   g_maxLotSeen  = MathMax(g_maxLotSeen, lot);
}

//+------------------------------------------------------------------+
//| Підсумок у журнал наприкінці тесту                               |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   PrintFormat("Найдовша серія: до угоди №%d, найбільший лот: %.2f, програних серій: %d",
               g_maxStepSeen + 1, g_maxLotSeen, g_seriesLost);
}

//+------------------------------------------------------------------+
//| Мартингейл: після збитку — крок угору, після прибутку — на старт |
//+------------------------------------------------------------------+
void UpdateStep()
{
   ulong  ticket = 0;
   double profit = 0.0;
   if(!GetLastClosedDeal(ticket, profit) || ticket == g_lastDeal)
      return;                       // нової закритої угоди немає
   g_lastDeal = ticket;

   if(profit < 0.0)
   {
      g_step++;                     // збиток — збільшуємо лот
      if(g_step >= InpMaxSteps)
      {
         PrintFormat("Серію з %d збитків поспіль програно. Повернення до стартового лота.",
                     InpMaxSteps);
         g_seriesLost++;
         g_step = 0;
      }
   }
   else
      g_step = 0;                   // прибуток — назад до стартового лота
}

//+------------------------------------------------------------------+
//| Чи є відкрита позиція цього радника                              |
//+------------------------------------------------------------------+
bool HasOpenPosition()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket > 0 &&
         PositionGetString(POSITION_SYMBOL) == _Symbol &&
         PositionGetInteger(POSITION_MAGIC) == (long)InpMagic)
         return(true);
   }
   return(false);
}

//+------------------------------------------------------------------+
//| Остання закрита угода радника: тікет і результат                 |
//+------------------------------------------------------------------+
bool GetLastClosedDeal(ulong &ticket, double &profit)
{
   if(!HistorySelect(0, TimeCurrent()))
      return(false);

   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
   {
      ulong t = HistoryDealGetTicket(i);
      if(t == 0)
         continue;
      if(HistoryDealGetString(t, DEAL_SYMBOL) != _Symbol)
         continue;
      if(HistoryDealGetInteger(t, DEAL_MAGIC) != (long)InpMagic)
         continue;
      if(HistoryDealGetInteger(t, DEAL_ENTRY) != DEAL_ENTRY_OUT)
         continue;

      ticket = t;
      profit = HistoryDealGetDouble(t, DEAL_PROFIT)
             + HistoryDealGetDouble(t, DEAL_SWAP)
             + HistoryDealGetDouble(t, DEAL_COMMISSION);
      return(true);
   }
   return(false);
}

//+------------------------------------------------------------------+
//| Округлення лота під вимоги символу                               |
//+------------------------------------------------------------------+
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
