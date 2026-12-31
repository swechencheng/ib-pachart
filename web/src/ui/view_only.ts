/** What a page that may only look says about it, in two lines: its own address, and where that has to be added. */
export function viewOnlyWords(address: string): readonly [string, string] {
  return [`View only. To trade here add ${address}`, "to server.trading_clients in config/app.json."];
}
