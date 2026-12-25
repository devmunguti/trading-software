
//+------------------------------------------------------------------+
//|                                                  SNR_Feeder.mq5  |
//|                    SNR STORYLINES - MT5 DATA FEEDER              |
//+------------------------------------------------------------------+
//| FEATURES                                                         |
//| 1. Automatically detects all MT5 Market Watch symbols            |
//| 2. Monitors H1, H4, D1, W1 and MN1                               |
//| 3. Sends only CLOSED candles                                     |
//| 4. Uploads historical candles on first connection               |
//| 5. Detects newly added Market Watch symbols                      |
//| 6. Maintains individual symbol/timeframe checkpoints            |
//| 7. Sends closed trading deals                                    |
//| 8. Supports HTTP authentication using X-API-Key                  |
//| 9. Automatically retries failed uploads                          |
//| 10. READ ONLY - NEVER PLACES OR MANAGES TRADES                    |
//+------------------------------------------------------------------+

#property copyright "SNR Storylines"
#property version   "1.03"
#property description "Read-only MT5 Market Watch candle, quote, and deal feeder."

//+------------------------------------------------------------------+
//| INPUT SETTINGS                                                   |
//+------------------------------------------------------------------+

input string InpBackendUrl  = "http://127.0.0.1:8000";
input string InpApiKey      = "";       // Backend INGEST_API_KEY

input int InpTimerSec       = 5;        // Processing interval
input int InpTimeoutMs      = 30000;    // HTTP timeout
input int InpChunkBars      = 400;      // Candles per HTTP request
input int InpMaxLiveBars    = 8;        // Maximum bars considered live
input int InpQuoteIntervalSec = 30;     // Current bid/ask upload interval

// Historical candles per timeframe

input int InpHistH1         = 2500;
input int InpHistH4         = 1500;
input int InpHistD1         = 700;
input int InpHistW1         = 320;
input int InpHistMN1        = 120;

// Trading deals

input bool InpSendDeals     = true;

// Re-upload historical data on next initialization

input bool InpResendAll     = false;

//+------------------------------------------------------------------+
//| GLOBAL VARIABLES                                                 |
//+------------------------------------------------------------------+

#define TF_COUNT 5

string          g_symbols[];

ENUM_TIMEFRAMES g_tfs[TF_COUNT];

string          g_names[TF_COUNT];

int             g_hist[TF_COUNT];

string          g_base = "";

datetime        g_nextTry = 0;

datetime        g_lastQuoteUpload = 0;

bool            g_pinged = false;

int             g_lastSymbolCount = -1;

//+------------------------------------------------------------------+
//| GENERATE UNIQUE GLOBAL VARIABLE NAME                             |
//+------------------------------------------------------------------+

string GVName(const string sym, const int t)
{
   return "SNRF|" + sym + "|" + g_names[t];
}

//+------------------------------------------------------------------+
//| INITIALIZE TIMEFRAMES                                            |
//+------------------------------------------------------------------+

void InitializeTimeframes()
{
   g_tfs[0] = PERIOD_H1;
   g_names[0] = "H1";
   g_hist[0] = InpHistH1;

   g_tfs[1] = PERIOD_H4;
   g_names[1] = "H4";
   g_hist[1] = InpHistH4;

   g_tfs[2] = PERIOD_D1;
   g_names[2] = "D1";
   g_hist[2] = InpHistD1;

   g_tfs[3] = PERIOD_W1;
   g_names[3] = "W1";
   g_hist[3] = InpHistW1;

   g_tfs[4] = PERIOD_MN1;
   g_names[4] = "MN1";
   g_hist[4] = InpHistMN1;
}

//+------------------------------------------------------------------+
//| REFRESH ALL MARKET WATCH SYMBOLS                                 |
//+------------------------------------------------------------------+

bool RefreshMarketWatchSymbols()
{
   int total = SymbolsTotal(true);

   if(total <= 0)
   {
      Print("SNR_Feeder: No symbols available in Market Watch.");

      return false;
   }

   string updatedSymbols[];

   ArrayResize(updatedSymbols, total);

   int count = 0;

   for(int i = 0; i < total; i++)
   {
      string symbol = SymbolName(i, true);

      if(StringLen(symbol) == 0)
         continue;

      updatedSymbols[count] = symbol;

      count++;
   }

   if(count <= 0)
      return false;

   ArrayResize(updatedSymbols, count);

   // Update active symbol list

   ArrayResize(g_symbols, count);

   for(int i = 0; i < count; i++)
   {
      g_symbols[i] = updatedSymbols[i];
   }

   // Log symbol count changes

   if(count != g_lastSymbolCount)
   {
      PrintFormat(
         "SNR_Feeder: Market Watch refreshed. Monitoring %d symbols.",
         count
      );

      g_lastSymbolCount = count;
   }

   return true;
}

//+------------------------------------------------------------------+
//| EXPERT ADVISOR INITIALIZATION                                    |
//+------------------------------------------------------------------+

int OnInit()
{
   Print("==============================================");

   Print("SNR STORYLINES - MT5 FEEDER INITIALIZING");

   Print("==============================================");

   // Initialize timeframes

   InitializeTimeframes();

   // Validate configuration

   if(StringLen(InpBackendUrl) == 0 ||
      StringLen(InpApiKey) == 0)
   {
      Print("ERROR: Backend URL or API key is missing.");

      return INIT_PARAMETERS_INCORRECT;
   }

   if(InpTimerSec < 1 ||
      InpTimeoutMs < 1000 ||
      InpChunkBars < 1 ||
      InpMaxLiveBars < 0 ||
      InpQuoteIntervalSec < 5)
   {
      Print("ERROR: Invalid EA configuration.");

      return INIT_PARAMETERS_INCORRECT;
   }

   for(int t = 0; t < TF_COUNT; t++)
   {
      if(g_hist[t] < 1)
      {
         Print("ERROR: Historical candle counts must be positive.");

         return INIT_PARAMETERS_INCORRECT;
      }
   }

   // Clean backend URL

   g_base = InpBackendUrl;

   StringTrimLeft(g_base);

   StringTrimRight(g_base);

   while(
      StringLen(g_base) > 0 &&
      StringGetCharacter(g_base, StringLen(g_base) - 1) == '/'
   )
   {
      g_base = StringSubstr(
         g_base,
         0,
         StringLen(g_base) - 1
      );
   }

   if(StringLen(g_base) == 0)
      return INIT_PARAMETERS_INCORRECT;

   // Detect Market Watch symbols

   if(!RefreshMarketWatchSymbols())
   {
      Print("ERROR: Market Watch contains no available symbols.");

      return INIT_FAILED;
   }

   // Reset historical upload checkpoints if requested

   if(InpResendAll)
   {
      for(int s = 0; s < ArraySize(g_symbols); s++)
      {
         for(int t = 0; t < TF_COUNT; t++)
         {
            GlobalVariableDel(
               GVName(g_symbols[s], t)
            );
         }
      }

      GlobalVariableDel("SNRF|deals_from");

      Print("SNR_Feeder: Historical upload checkpoints reset.");
   }

   // Start timer

   if(!EventSetTimer(MathMax(1, InpTimerSec)))
   {
      PrintFormat(
         "ERROR: Could not start timer. Error: %d",
         GetLastError()
      );

      return INIT_FAILED;
   }

   PrintFormat(
      "SNR_Feeder initialized successfully. Backend: %s",
      g_base
   );

   PrintFormat(
      "Monitoring %d Market Watch symbols.",
      ArraySize(g_symbols)
   );

   Print("Timeframes: H1, H4, D1, W1, MN1");

   Print("Trading operations: DISABLED");

   Print("==============================================");

   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
//| EXPERT ADVISOR DEINITIALIZATION                                  |
//+------------------------------------------------------------------+

void OnDeinit(const int reason)
{
   EventKillTimer();

   Print("SNR_Feeder stopped.");

   Print("Reason: ", reason);
}

//+------------------------------------------------------------------+
//| TICK EVENT                                                       |
//+------------------------------------------------------------------+

void OnTick()
{
   // No trading operations.
   // All data processing is handled by OnTimer().
}

//+------------------------------------------------------------------+
//| TIMER EVENT                                                      |
//+------------------------------------------------------------------+

void OnTimer()
{
   // Respect retry delay

   if(TimeLocal() < g_nextTry)
      return;

   string resp;

   // Backend health check

   if(!g_pinged)
   {
      int pingCode = HttpCall(
         "GET",
         "/health",
         "",
         resp
      );

      if(pingCode >= 200 && pingCode < 300)
      {
         Print("SNR_Feeder: Backend connection successful.");
      }
      else
      {
         PrintFormat(
            "SNR_Feeder: Backend health check returned HTTP %d.",
            pingCode
         );
      }

      g_pinged = true;
   }

   // Refresh Market Watch automatically

   if(!RefreshMarketWatchSymbols())
   {
      g_nextTry = TimeLocal() + 15;

      return;
   }

   bool ok = true;

   int symbolCount = ArraySize(g_symbols);

   // Process every Market Watch symbol

   for(int s = 0; s < symbolCount && ok; s++)
   {
      string symbol = g_symbols[s];

      // Process all five timeframes

      for(int t = 0; t < TF_COUNT && ok; t++)
      {
         ok = ProcessSeries(symbol, t);
      }
   }

   // Upload closed deals

   if(ok && InpSendDeals)
   {
      ok = ProcessDeals();
   }

   if(ok && (g_lastQuoteUpload == 0 ||
             TimeLocal() - g_lastQuoteUpload >= InpQuoteIntervalSec))
   {
      ok = ProcessQuotes();

      if(ok)
         g_lastQuoteUpload = TimeLocal();
   }

   // Handle errors

   if(!ok)
   {
      g_nextTry = TimeLocal() + 15;

      Print(
         "SNR_Feeder: Upload failed. Retrying in 15 seconds."
      );
   }
   else
   {
      g_nextTry = 0;
   }
}

//+------------------------------------------------------------------+
//| SEND CURRENT MARKET WATCH BID/ASK QUOTES                         |
//+------------------------------------------------------------------+

bool ProcessQuotes()
{
   string quotes = "";
   int count = 0;

   for(int s = 0; s < ArraySize(g_symbols); s++)
   {
      string symbol = g_symbols[s];
      MqlTick tick;

      if(!SymbolInfoTick(symbol, tick) || tick.time <= 0 ||
         tick.bid <= 0 || tick.ask < tick.bid)
      {
         continue;
      }

      int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
      double point = SymbolInfoDouble(symbol, SYMBOL_POINT);

      if(count > 0)
         quotes += ",";

      quotes +=
         "{\"symbol\":\"" + symbol +
         "\",\"time\":" + IntegerToString((long)tick.time) +
         ",\"bid\":" + DoubleToString(tick.bid, digits) +
         ",\"ask\":" + DoubleToString(tick.ask, digits) +
         ",\"point\":" + DoubleToString(point, 8) +
         ",\"digits\":" + IntegerToString(digits) +
         "}";
      count++;
   }

   if(count == 0)
      return true;

   long offset = (long)(TimeTradeServer() - TimeGMT());
   string body =
      "{\"server_time\":" + IntegerToString((long)TimeTradeServer()) +
      ",\"server_utc_offset\":" + IntegerToString(offset) +
      ",\"quotes\":[" + quotes + "]}";
   string response;
   int code = HttpCall("POST", "/api/ingest/quotes", body, response);

   if(code < 200 || code >= 300)
   {
      PrintFormat(
         "SNR_Feeder: Quote upload failed. HTTP=%d Response=%s",
         code,
         StringSubstr(response, 0, 200)
      );
      return false;
   }

   return true;
}

//+------------------------------------------------------------------+
//| PROCESS CLOSED CANDLE SERIES                                     |
//+------------------------------------------------------------------+

bool ProcessSeries(const string sym, const int t)
{
   ENUM_TIMEFRAMES tf = g_tfs[t];

   // Get last fully closed candle

   datetime lastClosed = iTime(sym, tf, 1);

   if(lastClosed <= 0)
      return true;

   // Retrieve upload checkpoint

   string gv = GVName(sym, t);

   bool first = !GlobalVariableCheck(gv);

   datetime lastSent = 0;

   if(!first)
   {
      lastSent = (datetime)(long)GlobalVariableGet(gv);
   }

   // No new candle

   if(!first && lastSent >= lastClosed)
      return true;

   MqlRates rates[];

   ArraySetAsSeries(rates, false);

   int copied = 0;

   // Initial historical upload

   if(first)
   {
      copied = CopyRates(
         sym,
         tf,
         1,
         g_hist[t],
         rates
      );
   }
   else
   {
      // Upload candles after previous successful checkpoint

      copied = CopyRates(
         sym,
         tf,
         lastSent + 1,
         lastClosed,
         rates
      );
   }

   if(copied <= 0)
   {
      return true;
   }

   // Classify upload

   bool backfill = first || copied > InpMaxLiveBars;

   // Send candle data

   if(!SendBars(
      sym,
      t,
      rates,
      copied,
      backfill
   ))
   {
      return false;
   }

   // Save checkpoint after successful upload

   GlobalVariableSet(
      gv,
      (double)(long)rates[copied - 1].time
   );

   // Log upload

   if(backfill)
   {
      PrintFormat(
         "SNR_Feeder: Uploaded %d historical %s candles for %s.",
         copied,
         g_names[t],
         sym
      );
   }
   else
   {
      PrintFormat(
         "SNR_Feeder: Uploaded %d new %s candles for %s.",
         copied,
         g_names[t],
         sym
      );
   }

   return true;
}

//+------------------------------------------------------------------+
//| SEND CLOSED CANDLES TO NODE.JS BACKEND                           |
//+------------------------------------------------------------------+

bool SendBars(
   const string sym,
   const int t,
   MqlRates &rates[],
   const int count,
   const bool backfill
)
{
   int digits = (int)SymbolInfoInteger(
      sym,
      SYMBOL_DIGITS
   );

   double point = SymbolInfoDouble(
      sym,
      SYMBOL_POINT
   );

   long offset = (long)(
      TimeTradeServer() - TimeGMT()
   );

   int sent = 0;

   // Divide candles into HTTP chunks

   while(sent < count)
   {
      int n = (int)MathMin(
         InpChunkBars,
         count - sent
      );

      bool isFinalChunk = (sent + n >= count);

      // Construct JSON request

      string body =
         "{\"symbol\":\"" + sym +
         "\",\"tf\":\"" + g_names[t] + "\"";

      body +=
         ",\"point\":" +
         DoubleToString(point, 8);

      body +=
         ",\"digits\":" +
         IntegerToString(digits);

      body +=
         ",\"server_utc_offset\":" +
         IntegerToString(offset);

      body +=
         ",\"backfill\":" +
         (backfill ? "true" : "false");

      body +=
         ",\"final\":" +
         (isFinalChunk ? "true" : "false");

      body += ",\"bars\":[";

      // Add candle data

      for(int k = 0; k < n; k++)
      {
         MqlRates r = rates[sent + k];

         if(k > 0)
            body += ",";

         body +=
            "[" +
            IntegerToString((long)r.time) + "," +
            DoubleToString(r.open, digits) + "," +
            DoubleToString(r.high, digits) + "," +
            DoubleToString(r.low, digits) + "," +
            DoubleToString(r.close, digits) + "," +
            IntegerToString((long)r.tick_volume) +
            "]";
      }

      body += "]}";

      string resp;

      int code = HttpCall(
         "POST",
         "/api/ingest/bars",
         body,
         resp
      );

      // Check HTTP response

      if(code < 200 || code >= 300)
      {
         PrintFormat(
            "SNR_Feeder: Candle upload failed. Symbol=%s TF=%s HTTP=%d Response=%s",
            sym,
            g_names[t],
            code,
            StringSubstr(resp, 0, 200)
         );

         return false;
      }

      sent += n;
   }

   return true;
}

//+------------------------------------------------------------------+
//| PROCESS CLOSED TRADING DEALS                                    |
//+------------------------------------------------------------------+

bool ProcessDeals()
{
   string gv = "SNRF|deals_from";

   datetime from;

   // Get previous deal checkpoint

   if(GlobalVariableCheck(gv))
   {
      from = (datetime)(long)GlobalVariableGet(gv);
   }
   else
   {
      from = TimeCurrent() - 2 * 86400;
   }

   datetime to = TimeCurrent() + 3600;

   if(!HistorySelect(from, to))
   {
      Print("SNR_Feeder: Could not select trading history.");

      return true;
   }

   int total = HistoryDealsTotal();

   if(total <= 0)
      return true;

   string arr = "";

   int cnt = 0;

   datetime maxT = from;

   // Read historical deals

   for(int i = 0; i < total; i++)
   {
      ulong ticket = HistoryDealGetTicket(i);

      if(ticket == 0)
         continue;

      long type = HistoryDealGetInteger(
         ticket,
         DEAL_TYPE
      );

      // Only BUY and SELL deals

      if(type != DEAL_TYPE_BUY &&
         type != DEAL_TYPE_SELL)
      {
         continue;
      }

      long entry = HistoryDealGetInteger(
         ticket,
         DEAL_ENTRY
      );

      string e = "other";

      if(entry == DEAL_ENTRY_IN)
      {
         e = "in";
      }
      else if(entry == DEAL_ENTRY_OUT ||
              entry == DEAL_ENTRY_OUT_BY)
      {
         e = "out";
      }
      else if(entry == DEAL_ENTRY_INOUT)
      {
         e = "inout";
      }

      datetime dt = (datetime)HistoryDealGetInteger(
         ticket,
         DEAL_TIME
      );

      double profit =
         HistoryDealGetDouble(ticket, DEAL_PROFIT) +
         HistoryDealGetDouble(ticket, DEAL_SWAP) +
         HistoryDealGetDouble(ticket, DEAL_COMMISSION);

      if(cnt > 0)
         arr += ",";

      arr +=
         "{\"ticket\":" +
         IntegerToString((long)ticket) +

         ",\"time\":" +
         IntegerToString((long)dt) +

         ",\"symbol\":\"" +
         HistoryDealGetString(ticket, DEAL_SYMBOL) +

         "\",\"type\":\"" +
         (type == DEAL_TYPE_BUY ? "buy" : "sell") +

         "\",\"entry\":\"" +
         e +

         "\",\"volume\":" +
         DoubleToString(
            HistoryDealGetDouble(ticket, DEAL_VOLUME),
            2
         ) +

         ",\"price\":" +
         DoubleToString(
            HistoryDealGetDouble(ticket, DEAL_PRICE),
            5
         ) +

         ",\"profit\":" +
         DoubleToString(profit, 2) +

         ",\"position_id\":" +
         IntegerToString(
            HistoryDealGetInteger(ticket, DEAL_POSITION_ID)
         ) +

         ",\"magic\":" +
         IntegerToString(
            HistoryDealGetInteger(ticket, DEAL_MAGIC)
         ) +

         "}";

      cnt++;

      if(dt > maxT)
         maxT = dt;
   }

   if(cnt == 0)
      return true;

   // Construct deals JSON

   long offset = (long)(
      TimeTradeServer() - TimeGMT()
   );

   string body =
      "{\"server_time\":" +
      IntegerToString((long)TimeTradeServer()) +

      ",\"server_utc_offset\":" +
      IntegerToString(offset) +

      ",\"deals\":[" +
      arr +
      "]}";

   string resp;

   int code = HttpCall(
      "POST",
      "/api/ingest/deals",
      body,
      resp
   );

   if(code < 200 || code >= 300)
   {
      PrintFormat(
         "SNR_Feeder: Deal upload failed. HTTP=%d Response=%s",
         code,
         StringSubstr(resp, 0, 200)
      );

      return false;
   }

   // Update checkpoint after successful upload

   GlobalVariableSet(
      gv,
      (double)(long)maxT
   );

   PrintFormat(
      "SNR_Feeder: Successfully uploaded %d trading deals.",
      cnt
   );

   return true;
}

//+------------------------------------------------------------------+
//| HTTP COMMUNICATION WITH BACKEND                                  |
//+------------------------------------------------------------------+

int HttpCall(
   const string method,
   const string path,
   const string body,
   string &resp
)
{
   char post[];

   char result[];

   string resHeaders;

   // Authentication and JSON headers

   string headers =
      "Content-Type: application/json\r\n" +
      "X-API-Key: " + InpApiKey + "\r\n";

   // Convert request body to UTF-8

   if(StringLen(body) > 0)
   {
      int n = StringToCharArray(
         body,
         post,
         0,
         WHOLE_ARRAY,
         CP_UTF8
      );

      if(n > 0)
      {
         // Remove null terminator

         ArrayResize(post, n - 1);
      }
   }
   else
   {
      ArrayResize(post, 0);
   }

   ResetLastError();

   // Send HTTP request

   int code = WebRequest(
      method,
      g_base + path,
      headers,
      InpTimeoutMs,
      post,
      result,
      resHeaders
   );

   // Handle connection errors

   if(code == -1)
   {
      int err = GetLastError();

      resp = "";

      PrintFormat(
         "SNR_Feeder: WebRequest error %d. Check MT5 WebRequest permissions. Backend: %s",
         err,
         g_base
      );

      return -1;
   }

   // Decode backend response

   resp = CharArrayToString(
      result,
      0,
      WHOLE_ARRAY,
      CP_UTF8
   );

   return code;
}

//+------------------------------------------------------------------+
//| END OF SNR STORYLINES FEEDER                                     |
//+------------------------------------------------------------------+
