
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from bot.historical_data import get_historical_prices
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager
from bot.stock_search import search_stocks
from bot.strategy import generate_signal
from backtesting.backtester import Backtester

from bot.intraday_data import get_intraday_candles
from bot.paper_simulator import PaperSimulator
from bot.intraday_runner import IntradayRunner


st.set_page_config(
    page_title="Paper Trading Bot",
    page_icon="📈",
    layout="wide",
)

st.title("📈 Paper Trading Bot")
st.caption(
    "Historical-data backtests · Intraday paper simulation · "
    "No live orders"
)


# =========================================================
# SIDEBAR: HISTORICAL BACKTEST SETTINGS
# =========================================================

with st.sidebar:
    st.header("⚙️ Backtest Settings")

    search_query = st.text_input(
        "Search stocks by name or ticker",
        placeholder="e.g. Ford or SOFI",
    )

    if st.button("Search stocks", use_container_width=True):
        try:
            with st.spinner("Searching stocks..."):
                st.session_state["stock_search_results"] = search_stocks(
                    search_query
                )

            st.session_state.pop("historical_prices", None)
            st.session_state.pop("backtest_output", None)

        except Exception as exc:
            st.session_state.pop("stock_search_results", None)
            st.error(f"Stock search failed: {exc}")

    default_stocks = [
        {"symbol": "AAPL", "name": "Apple", "type": "EQUITY"},
        {"symbol": "MSFT", "name": "Microsoft", "type": "EQUITY"},
        {"symbol": "NVDA", "name": "NVIDIA", "type": "EQUITY"},
        {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "type": "ETF"},
    ]

    stock_options = st.session_state.get(
        "stock_search_results",
        default_stocks,
    )

    selected_stock = st.selectbox(
        "Choose a stock or ETF",
        stock_options,
        format_func=lambda stock: (
            f"{stock['symbol']} — {stock['name']}"
        ),
    )

    symbol = selected_stock["symbol"]

    start_date = st.date_input(
        "Start date",
        value=date.today() - timedelta(days=365),
        max_value=date.today(),
    )

    end_date = st.date_input(
        "End date (exclusive)",
        value=date.today(),
        max_value=date.today(),
    )

    starting_cash = st.number_input(
        "Starting paper cash ($)",
        min_value=100.0,
        max_value=1_000_000.0,
        value=10_000.0,
        step=500.0,
    )

    max_trade_value = st.number_input(
        "Maximum trade value ($)",
        min_value=10.0,
        max_value=100_000.0,
        value=1_000.0,
        step=100.0,
    )

    shares = st.number_input(
        "Shares per trade",
        min_value=1,
        max_value=1000,
        value=1,
        step=1,
    )

    fetch_button = st.button(
        "Fetch Historical Prices",
        type="primary",
        use_container_width=True,
    )


# =========================================================
# HISTORICAL DATA FETCHING
# =========================================================

if fetch_button:
    if start_date >= end_date:
        st.error("Choose a start date before the end date.")

    else:
        try:
            with st.spinner("Fetching historical prices..."):
                prices = get_historical_prices(
                    symbol,
                    start_date,
                    end_date,
                )

            if not prices:
                raise ValueError(
                    "No historical prices were returned."
                )

            st.session_state["historical_prices"] = {
                "symbol": symbol,
                "start_date": start_date,
                "end_date": end_date,
                "prices": prices,
            }

            st.session_state.pop("backtest_output", None)

        except Exception as exc:
            st.error(
                f"Could not fetch historical prices: {exc}"
            )


# =========================================================
# HISTORICAL PRICE DISPLAY
# =========================================================

historical = st.session_state.get("historical_prices")

if historical is None:
    st.info(
        "Choose a stock and date range, then fetch historical prices."
    )

else:
    if historical["symbol"] != symbol:
        st.warning(
            "Fetch historical prices for the newly selected stock."
        )

    else:
        prices = historical["prices"]

        st.subheader(
            f"{symbol} Historical Closing Prices"
        )

        st.caption(
            f"{historical['start_date']} to "
            f"{historical['end_date']} "
            "(end date exclusive) · Adjusted daily closes"
        )

        price_frame = pd.DataFrame(
            {"Closing price ($)": prices}
        )

        st.line_chart(
            price_frame,
            y_label="Price ($)",
        )

        price_col1, price_col2, price_col3 = st.columns(3)

        price_col1.metric(
            "Daily price observations",
            len(prices),
        )

        price_col2.metric(
            "First closing price",
            f"${prices[0]:,.2f}",
        )

        price_col3.metric(
            "Latest closing price",
            f"${prices[-1]:,.2f}",
        )

        moving_average_period = 20

        st.info(
            f"Strategy: {moving_average_period}-trading-day "
            "rolling moving average. Each day's signal uses only "
            "earlier closing prices. The first 20 prices build "
            "the history; signals begin on the next price."
        )

        # -------------------------------------------------
        # RUN HISTORICAL BACKTEST
        # -------------------------------------------------

        if st.button(
            "Run Historical Backtest",
            type="primary",
            key="run_historical_backtest",
        ):
            try:
                broker = PaperBroker(
                    starting_cash=float(starting_cash)
                )

                risk_manager = RiskManager(
                    max_trade_value=float(max_trade_value)
                )

                backtester = Backtester(
                    generate_signal,
                    risk_manager,
                    broker,
                )

                signals, result = backtester.run(
                    symbol,
                    prices,
                    moving_average=None,
                    shares=int(shares),
                    moving_average_period=moving_average_period,
                )

                final_price = prices[-1]
                holdings = broker.positions.get(symbol, 0)
                holdings_value = holdings * final_price
                portfolio_value = broker.cash + holdings_value
                profit_loss = (
                    portfolio_value - result.starting_cash
                )

                st.session_state["backtest_output"] = {
                    "symbol": symbol,
                    "starting_cash": result.starting_cash,
                    "ending_cash": broker.cash,
                    "holdings": holdings,
                    "holdings_value": holdings_value,
                    "portfolio_value": portfolio_value,
                    "profit_loss": profit_loss,
                    "total_return": result.total_return,
                    "max_drawdown": result.max_drawdown,
                    "equity_curve": result.equity_curve,
                    "trades": result.trades,
                    "signals": signals,
                    "prices": prices,
                }

            except Exception as exc:
                st.error(f"Backtest failed: {exc}")

        # -------------------------------------------------
        # HISTORICAL BACKTEST RESULTS
        # -------------------------------------------------

        output = st.session_state.get("backtest_output")

        if output is not None and output["symbol"] == symbol:
            st.divider()
            st.subheader("📊 Backtest Results")

            c1, c2, c3, c4 = st.columns(4)

            c1.metric(
                "Starting Cash",
                f"${output['starting_cash']:,.2f}",
            )

            c2.metric(
                "Ending Cash",
                f"${output['ending_cash']:,.2f}",
            )

            c3.metric(
                "Portfolio Value",
                f"${output['portfolio_value']:,.2f}",
            )

            c4.metric(
                "Profit / Loss",
                f"${output['profit_loss']:,.2f}",
                delta=f"{output['profit_loss']:+,.2f}",
            )

            st.subheader("Performance and Risk")

            m1, m2 = st.columns(2)

            m1.metric(
                "Total Return",
                f"{output['total_return']:.2%}",
                help=(
                    "Percentage change in total portfolio value "
                    "relative to its starting value."
                ),
            )

            m2.metric(
                "Maximum Drawdown",
                f"{output['max_drawdown']:.2%}",
                help=(
                    "Largest percentage decline from a previous "
                    "portfolio value peak during the simulation."
                ),
            )

            st.caption(
                "Maximum drawdown is shown as a positive percentage: "
                "a larger value means a deeper decline."
            )

            st.subheader("Portfolio Equity Curve")

            equity_curve = output["equity_curve"]

            if equity_curve:
                equity_frame = pd.DataFrame(
                    {
                        "Portfolio value ($)": equity_curve,
                    },
                    index=range(1, len(equity_curve) + 1),
                )

                equity_frame.index.name = "Trading step"

                st.line_chart(
                    equity_frame,
                    y_label="Portfolio value ($)",
                )

                st.caption(
                    "Each point represents simulated cash plus "
                    "the market value of holdings at that step."
                )

            else:
                st.info(
                    "No equity-curve data is available for this backtest."
                )

            st.subheader("Holdings and Activity")

            h1, h2, h3 = st.columns(3)

            h1.metric(
                "Completed Trades",
                output["trades"],
            )

            h2.metric(
                "Shares Held at End",
                output["holdings"],
            )

            h3.metric(
                "Ending Holdings Value",
                f"${output['holdings_value']:,.2f}",
            )

            st.subheader("Signal History")

            signals_frame = pd.DataFrame(
                {
                    "Step": range(
                        1,
                        len(output["signals"]) + 1,
                    ),
                    "Closing price ($)": output["prices"],
                    "Signal": output["signals"],
                }
            )

            st.dataframe(
                signals_frame,
                use_container_width=True,
                hide_index=True,
            )

            st.warning(
                "This is a simplified historical simulation. It "
                "excludes transaction fees, slippage, and taxes. "
                "Historical results do not predict future performance."
            )


# =========================================================
# INTRADAY PAPER SIMULATION
# =========================================================

st.divider()
st.header("⏱️ Intraday Paper Simulation")

st.caption(
    "Intraday market data · Simulated trades only · No live orders"
)

st.warning(
    "Yahoo Finance data may be delayed or incomplete. This simulation "
    "is for testing and learning, not a prediction of future results."
)

intraday_period = st.selectbox(
    "Intraday data window",
    options=["1d", "5d"],
    index=0,
    key="intraday_period",
)

intraday_interval = st.selectbox(
    "Candle interval",
    options=["5m", "15m", "30m", "60m"],
    index=0,
    key="intraday_interval",
)

intraday_starting_cash = st.number_input(
    "Intraday starting cash ($)",
    min_value=100.0,
    max_value=1_000_000.0,
    value=10_000.0,
    step=500.0,
    key="intraday_starting_cash",
)

intraday_shares = st.number_input(
    "Intraday shares per trade",
    min_value=1,
    max_value=1000,
    value=1,
    step=1,
    key="intraday_shares",
)

if st.button(
    "Fetch and Process Intraday Data",
    type="primary",
    key="run_intraday_simulation",
):
    try:
        with st.spinner("Fetching intraday candles..."):
            candles = get_intraday_candles(
                symbol=symbol,
                period=intraday_period,
                interval=intraday_interval,
            )

        if not candles:
            raise ValueError(
                "No intraday candles were returned."
            )

        simulator = PaperSimulator(
            starting_cash=float(intraday_starting_cash)
        )

        runner = IntradayRunner(
            simulator=simulator,
            moving_average_period=20,
            shares=int(intraday_shares),
        )

        results = runner.process_candles(
            symbol,
            candles,
        )

        st.session_state["intraday_output"] = {
            "symbol": symbol,
            "period": intraday_period,
            "interval": intraday_interval,
            "results": results,
            "runner": runner,
            "simulator": simulator,
            "candles": candles,
        }

    except Exception as exc:
        st.error(
            f"Intraday simulation failed: {exc}"
        )


# =========================================================
# INTRADAY RESULTS
# =========================================================

intraday_output = st.session_state.get("intraday_output")

if intraday_output is not None:
    if intraday_output["symbol"] != symbol:
        st.info(
            "The displayed intraday results belong to "
            f"{intraday_output['symbol']}. Fetch data again to run "
            f"a fresh simulation for {symbol}."
        )

    else:
        runner = intraday_output["runner"]
        simulator = intraday_output["simulator"]
        results = intraday_output["results"]
        candles = intraday_output["candles"]

        st.subheader(
            f"{symbol} Intraday Results"
        )

        latest_candle = candles[-1]

        st.caption(
            f"Latest returned candle: "
            f"{latest_candle.timestamp.isoformat()} · "
            f"Interval: {intraday_output['interval']} · "
            "Timestamp as provided by the data source"
        )

        latest_price = latest_candle.close
        portfolio_value = runner.portfolio_value()
        profit_loss = simulator.profit_loss(
            runner.latest_prices
        )

        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Latest Candle Close",
            f"${latest_price:,.2f}",
        )

        col2.metric(
            "Simulated Cash",
            f"${simulator.cash:,.2f}",
        )

        col3.metric(
            "Portfolio Value",
            f"${portfolio_value:,.2f}",
        )

        col4.metric(
            "Paper Profit / Loss",
            f"${profit_loss:,.2f}",
            delta=f"{profit_loss:+,.2f}",
        )

        holdings = simulator.positions.get(symbol, 0)

        st.metric(
            "Shares Held",
            holdings,
        )

        st.subheader("Intraday Closing Prices")

        chart_frame = pd.DataFrame(
            {
                "Close ($)": [
                    candle.close for candle in candles
                ],
            },
            index=[
                candle.timestamp for candle in candles
            ],
        )

        st.line_chart(
            chart_frame,
            y_label="Price ($)",
        )

        st.subheader("Signal History")

        if results:
            signals_frame = pd.DataFrame(
                [
                    {
                        "Timestamp": result.timestamp.isoformat(),
                        "Price ($)": result.price,
                        "Moving Average ($)": result.moving_average,
                        "Signal": result.signal,
                        "Trade Executed": result.trade_executed,
                    }
                    for result in results
                ]
            )

            st.dataframe(
                signals_frame,
                use_container_width=True,
                hide_index=True,
            )

        else:
            st.info(
                "No new candles were processed."
            )

        st.subheader("Simulated Trade History")

        if simulator.trades:
            trades_frame = pd.DataFrame(
                [
                    {
                        "Timestamp": trade.timestamp.isoformat(),
                        "Symbol": trade.symbol,
                        "Side": trade.side,
                        "Shares": trade.shares,
                        "Price ($)": trade.price,
                        "Total ($)": trade.total,
                    }
                    for trade in simulator.trades
                ]
            )

            st.dataframe(
                trades_frame,
                use_container_width=True,
                hide_index=True,
            )

        else:
            st.info(
                "No simulated trades were executed."
            )

        st.caption(
            "Each fetch starts a new simulation. Trades are not "
            "preserved across separate runs. Fees, slippage, and taxes "
            "are not included."
        )
