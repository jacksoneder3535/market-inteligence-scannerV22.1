import streamlit as st


def example():
    st.caption("Research note dated December 3, 2026. Check subsequent filings when reviewing this thesis.")
    st.write("argenx reported $4.15 billion of 2025 product net sales, including $3.53 billion in the US. VYVGART sales in the first nine months of 2026 reached $4.53 billion. Third-quarter operating profit rose to $486 million from $346 million a year earlier.")
    st.link_button("argenx 2025 annual filing","https://www.sec.gov/Archives/edgar/data/1697862/000169786226000032/argx-20251231.htm")
    st.link_button("argenx Q3 2026 results","https://www.sec.gov/Archives/edgar/data/1697862/000169786226000034/a02earningspressreleaseq3.htm")
    st.write("UCB reported 2025 RYSTIGGO sales of €332 million and ZILBRYSQ sales of €217 million. Amgen reported Q3 2026 UPLIZNA sales of $451 million across indications. The sales figures cover different periods and patient groups. Comparing them directly would overstate what we know about market share.")
    st.link_button("UCB annual financial statements","https://www.ucb.com/sites/default/files/2026-02/IAR_2025_Financial_Statements.pdf")
    st.link_button("Amgen quarterly results","https://www.amgen.com/newsroom/press-releases/2026/11/amgen-reports-third-quarter-2026-financial-results")
    st.write("I would strengthen the thesis if US coverage holds and a conservative sales scenario supports the observed valuation. I would weaken it if payer access narrows or new-patient growth slows across two reports. The company identified February 2027 as the FDA target month for pediatric generalized myasthenia gravis.")
