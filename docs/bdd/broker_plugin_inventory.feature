Feature: Broker plugin inventory
  Broker availability and supported exchanges are discovered from plugin metadata.

  # Source: utils/plugin_loader.py:17, broker/*/plugin.json
  Scenario Outline: Configured broker is discoverable as a plugin
    Given a plugin exists at "broker/<broker>/plugin.json"
    When broker capabilities are loaded at startup
    Then "<broker>" is available as a configured "<type>" broker
    And its supported exchanges come from plugin metadata

    Examples:
      | broker | type |
      | angel | IN_stock |
      | dhan | IN_stock |
      | dhan_sandbox | IN_stock |
      | fyers | IN_stock |
      | hdfcsecurities | IN_stock |
      | hdfcsky | IN_stock |
      | kotak | IN_stock |
      | shoonya | IN_stock |
      | upstox | IN_stock |
      | zerodha | IN_stock |
