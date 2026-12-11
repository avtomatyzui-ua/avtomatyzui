//+------------------------------------------------------------------+
//| Export_D1.mq5                                                    |
//| Службовий радник для відео «Сітка»: денні бари EURUSD 2021–2022. |
//| Нічого не торгує. ЛИШЕ ДЛЯ ТЕСТЕРА СТРАТЕГІЙ.                    |
//| Запуск: тестер, EURUSD, D1, з 2023.01.02 (історія 2021–2022       |
//| на цей момент уже доступна).                                     |
//+------------------------------------------------------------------+
#property copyright   "Автоматизуй"
#property version     "1.00"

bool g_done = false;

int OnInit()
{
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("Export_D1 працює лише в тестері стратегій.");
      return(INIT_FAILED);
   }
   return(INIT_SUCCEEDED);
}

void OnTick()
{
   if(g_done)
      return;
   MqlRates r[];
   int got = CopyRates(_Symbol, PERIOD_D1, D'2021.01.01', D'2022.12.31 23:59', r);
   if(got <= 0)
      return;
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
   g_done = true;
}
