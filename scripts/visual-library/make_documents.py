"""Write the demo documents (PDF) that the Researcher searches. Needs reportlab.

Usage: python make_documents.py <output directory>
Everything in them is invented.
"""

import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

NOTE = "Fictional document for product demonstrations. Aurora Coffee does not exist."

DOCUMENTS = {
    "porto-store-opening-plan.pdf": [
        ("Porto store opening plan", [
            "Aurora Coffee opens its third store in Porto on 12 March 2027. The store has 48 seats "
            "and a roasting corner that is visible from the street.",
            "The opening budget is 186,000 euros. Fit-out takes 112,000 euros, equipment 49,000 "
            "euros and launch marketing 25,000 euros.",
        ]),
        ("Milestones", [
            "The fit-out ends on 29 January 2027. Equipment is installed between 1 and 12 February. "
            "The team trains in the Braga store from 15 to 26 February.",
            "A soft opening for neighbours and suppliers takes place on 5 March, one week before "
            "the public opening.",
        ]),
        ("Known risks", [
            "The espresso machine has a delivery time of nine weeks. If it is ordered after 7 "
            "December 2026, it will not arrive before the installation window closes.",
            "The terrace licence is still being reviewed by the city. Without it the store opens "
            "with 32 indoor seats only.",
            "Two of the seven barista positions are open.",
        ]),
    ],
    "supplier-quality-guide.pdf": [
        ("Supplier quality guide", [
            "Green coffee is accepted with a moisture content between 10 and 12 percent and a "
            "cupping score of 84 points or more.",
            "Every delivery is sampled within 24 hours. Three samples of 100 grams are roasted "
            "and cupped by two people who do not know the supplier.",
        ]),
        ("Rejected deliveries", [
            "A delivery below 84 points is held for a second cupping on the next working day. If "
            "it fails again it is returned at the supplier's cost.",
            "The supplier is told in writing within three working days, with both score sheets.",
        ]),
    ],
    "customer-feedback-q3.pdf": [
        ("Customer feedback, third quarter", [
            "1,240 customers answered the survey in Lisbon and Braga. Overall satisfaction was 4.4 "
            "out of 5, up from 4.2 in the second quarter.",
            "Coffee quality scored 4.7, staff 4.6, waiting time 3.6 and seating 3.9.",
        ]),
        ("What customers ask for", [
            "Shorter waiting time between 8:30 and 9:30 is the most frequent request, named by 38 "
            "percent of the answers. Ordering ahead by phone is second, with 21 percent.",
            "Oat milk ran out on 11 days in Braga, which 9 percent of the answers mention.",
        ]),
    ],
}


def main(target: Path) -> None:
    styles = getSampleStyleSheet()
    target.mkdir(parents=True, exist_ok=True)
    for name, pages in DOCUMENTS.items():
        story: list = []
        for index, (heading, paragraphs) in enumerate(pages):
            if index:
                story.append(PageBreak())
            story.append(Paragraph(heading, styles["Title"]))
            for text in paragraphs:
                story += [Paragraph(text, styles["BodyText"]), Spacer(1, 10)]
            story += [Spacer(1, 24), Paragraph(NOTE, styles["Italic"])]
        SimpleDocTemplate(str(target / name), pagesize=A4, title=pages[0][0]).build(story)
        print(target / name)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
