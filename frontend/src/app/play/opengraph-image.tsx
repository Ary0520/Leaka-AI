import { ImageResponse } from "next/og";

export const alt = "Bug or Not? You vs an AI tester";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function Image() {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", background: "#FFD02E", color: "#141414" }}>
        <div style={{ display: "flex", flex: 1, flexDirection: "column", justifyContent: "center", padding: "0 72px" }}>
          <div style={{ fontSize: 168, fontWeight: 900, letterSpacing: -8, lineHeight: 1 }}>Bug or Not?</div>
          <div style={{ fontSize: 46, marginTop: 24 }}>Ten tiny apps. Some are broken. Can you beat the AI?</div>
        </div>
        <div style={{ display: "flex", height: 170, fontSize: 72, fontWeight: 900 }}>
          <div style={{ display: "flex", flex: 1, alignItems: "center", justifyContent: "center", background: "#DE3420", color: "#fff" }}>Bug</div>
          <div style={{ display: "flex", flex: 1, alignItems: "center", justifyContent: "center", background: "#141414", color: "#fff" }}>Not a bug</div>
        </div>
      </div>
    ),
    size,
  );
}
