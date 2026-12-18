import os
import sys

from spork_run import AspectRatio, FluxModel, SporkClient, Tool, ViewportPreset


def main() -> None:
    api_key = os.environ.get("SPORK_API_KEY")
    if not api_key:
        print("Set SPORK_API_KEY to run the live smoke test.", file=sys.stderr)
        sys.exit(1)

    spork = SporkClient(api_key=api_key, auto_idempotency_key=True)

    balance = spork.get_balance()
    assert balance["account_id"]
    print("1. get_balance:", balance["tier"], balance["total_available_credits"])

    quote = spork.estimate_cost(
        tool=Tool.IMAGE_GENERATE,
        model=FluxModel.KLEIN_4B,
        aspect_ratio=AspectRatio.R_16_9,
        transparent_background=True,
    )
    assert quote["credits"] == 3
    print("2. estimate_cost:", quote["credits"], quote["usd"])

    md = spork.url_to_markdown("https://example.com", only_main_content=True)
    assert "example domain" in md["markdown"].lower()
    print("3. url_to_markdown:", md["job_id"], len(md["markdown"]))

    pdf = spork.html_to_pdf_binary(
        html="<h1>Spork Smoke Test</h1><p>Zero-storage PDF check.</p>",
        format="A4",
        store=False,
    )
    assert pdf.data.startswith(b"%PDF-")
    print("4. html_to_pdf_binary:", len(pdf.data), pdf.job_id)

    shot = spork.screenshot(url="https://example.com", viewport_preset=ViewportPreset.DESKTOP)
    assert shot["url"]
    print("5. screenshot:", shot["job_id"], shot["output_bytes"])

    purged = spork.delete_job(shot["job_id"])
    assert purged["purged"] is True
    print("6. delete_job:", purged)

    print("ALL LIVE SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
