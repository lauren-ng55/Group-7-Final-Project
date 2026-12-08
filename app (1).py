from flask import Flask, render_template, request
import os
import sqlite3

app = Flask(__name__)
DATABASE = "lastResort.db"


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


@app.route("/", methods=["GET"])
def home():
    conn = get_db_connection()
    cursor = conn.cursor()

    # Get the selected wing, building and year
    wing_name = request.args.get("wingName", "Astoria West")
    building_id = request.args.get("buildingId", 1, type=int)
    year = request.args.get("year", "2026")

    # Get wings for dropdown
    cursor.execute("""
        SELECT *
        FROM wing
        ORDER BY wingId
    """)
    wings = cursor.fetchall()

    # Get buildings for dropdown
    cursor.execute("""
        SELECT *
        FROM building
        ORDER BY buildingId
    """)
    buildings = cursor.fetchall()
    # Get years for dropdown
    cursor.execute("""
        SELECT DISTINCT SUBSTR(transactionDateTime, 1, 4) AS year
        FROM transaction_usage
        ORDER BY year
    """)

    year_list = cursor.fetchall()

    # Query 1: Meeting room capacity
    cursor.execute("""
        SELECT w.wingName,
               COUNT(r.roomId) AS meetingRoomCount,
               AVG(r.seatingCapacity) AS avgSeatingCapacity
        FROM wing w
        JOIN floor f ON w.wingId = f.wingId
        JOIN room r ON f.floorId = r.floorId
        WHERE w.wingName = :wingName
        AND r.seatingCapacity IS NOT NULL
        AND r.seatingCapacity > 0
        GROUP BY w.wingId, w.wingName
    """, {"wingName": wing_name})

    meeting_capacity = cursor.fetchone()

        # Individual rooms with seating capacity by wing
    cursor.execute("""
        SELECT w.wingName,
               r.roomName,
               rt.typeName,
               r.seatingCapacity
        FROM wing w
        JOIN floor f ON w.wingId = f.wingId
        JOIN room r ON f.floorId = r.floorId
        JOIN room_type rt ON r.roomTypeId = rt.roomTypeId
        WHERE w.wingName = :wingName
        AND r.seatingCapacity IS NOT NULL
        AND r.seatingCapacity > 0
        ORDER BY r.seatingCapacity DESC
    """, {"wingName": wing_name})

    meeting_rooms = cursor.fetchall()

    # Query 3: Building with most occupied or repair rooms
    cursor.execute("""
        SELECT building.buildingName,
               COUNT(DISTINCT room.roomId) AS roomCount
        FROM building
        JOIN wing ON building.buildingId = wing.buildingId
        JOIN floor ON wing.wingId = floor.wingId
        JOIN room ON floor.floorId = room.floorId
        JOIN room_status ON room.statusId = room_status.statusId
        WHERE room_status.statusType IN ('occupied', 'repair')
        GROUP BY building.buildingId
        HAVING COUNT(DISTINCT room.roomId) = (
            SELECT MAX(roomCount)
            FROM (
                SELECT COUNT(DISTINCT room.roomId) AS roomCount
                FROM building
                JOIN wing ON building.buildingId = wing.buildingId
                JOIN floor ON wing.wingId = floor.wingId
                JOIN room ON floor.floorId = room.floorId
                JOIN room_status ON room.statusId = room_status.statusId
                WHERE room_status.statusType IN ('occupied', 'repair')
                GROUP BY building.buildingId
            ) AS buildingCounts
        )
    """)

    unavailable_rooms = cursor.fetchall()
        # Compare unavailable rooms across buildings
    cursor.execute("""
        SELECT building.buildingName,
               COUNT(DISTINCT room.roomId) AS roomCount
        FROM building
        JOIN wing ON building.buildingId = wing.buildingId
        JOIN floor ON wing.wingId = floor.wingId
        JOIN room ON floor.floorId = room.floorId
        JOIN room_status ON room.statusId = room_status.statusId
        WHERE room_status.statusType IN ('occupied', 'repair')
        GROUP BY building.buildingId, building.buildingName
        ORDER BY roomCount DESC
    """)

    building_comparison = cursor.fetchall()

    # Query 7: Monthly Hotel Revenue
    cursor.execute("""
        SELECT
            SUBSTR(transactionDateTime, 6, 2) AS month,
            SUM(transactionCharge) AS totalRevenue
        FROM transaction_usage
        WHERE SUBSTR(transactionDateTime, 1, 4) = CAST(:year AS TEXT)
        GROUP BY SUBSTR(transactionDateTime, 6, 2)
        ORDER BY month
    """, {"year": year})

    monthly_revenue = cursor.fetchall()
        # Include all 12 months, even without transactions
    revenue_by_month = {}

    for row in monthly_revenue:
        revenue_by_month[int(row["month"])] = row["totalRevenue"]

    monthly_revenue = []

    for month in range(1, 13):
        monthly_revenue.append({
            "month": month,
            "totalRevenue": revenue_by_month.get(month, 0)
        })

    # Calculate total annual revenue
    annual_revenue = sum(row["totalRevenue"] for row in monthly_revenue)

    # Month names
    month_names = [
        "January", "February", "March", "April",
        "May", "June", "July", "August",
        "September", "October", "November", "December"
    ]

    # Find the month with the highest revenue
    if monthly_revenue:
        highest_month = max(monthly_revenue, key=lambda row: row["totalRevenue"])
        highest_month_name = month_names[int(highest_month["month"]) - 1]
        highest_revenue = highest_month["totalRevenue"]
    else:
        highest_month_name = "N/A"
        highest_revenue = 0

    # Query 5: Customers with above-average charges
    cursor.execute("""
        SELECT customer.firstName,
               customer.lastName,
               SUM(charge_allocation.allocatedCharge) AS totalCharged
        FROM customer
        JOIN billing_party
            ON customer.customerId = billing_party.customerId
        JOIN charge_allocation
            ON billing_party.billingPartyId = charge_allocation.billingPartyId
        GROUP BY customer.customerId, customer.firstName, customer.lastName
        HAVING totalCharged > (
            SELECT AVG(totalCharged)
            FROM (
                SELECT SUM(charge_allocation.allocatedCharge) AS totalCharged
                FROM customer
                JOIN billing_party
                    ON customer.customerId = billing_party.customerId
                LEFT JOIN charge_allocation
                    ON billing_party.billingPartyId = charge_allocation.billingPartyId
                GROUP BY customer.customerId
            )
        )
        ORDER BY totalCharged DESC
    """)

    customer_charges = cursor.fetchall()

    # Query 6: Accessible nonsmoking rooms
    cursor.execute("""
        SELECT b.buildingName, w.wingName,
               f.floorNumber, r.roomName, r.sleepingCapacity
        FROM building b
        JOIN wing w ON w.buildingId = b.buildingId
        JOIN floor f ON f.wingId = w.wingId
        JOIN room r ON r.floorId = f.floorId
        WHERE b.buildingId = :buildingId
        AND r.smokingStatus = 0
        AND w.handicapAccessible = 1
        AND r.sleepingCapacity >= 2
        ORDER BY w.wingName, f.floorNumber, r.roomName
    """, {"buildingId": building_id})

    accessible_rooms = cursor.fetchall()

    conn.close()

    return render_template(
        "index.html",
        wings=wings,
        buildings=buildings,
        selectedWing=wing_name,
        selectedBuilding=building_id,
        meetingCapacity=meeting_capacity,
        meetingRooms=meeting_rooms,
        unavailableRooms=unavailable_rooms,
        buildingComparison=building_comparison,
        customerCharges=customer_charges,
        accessibleRooms=accessible_rooms,
        yearList=year_list,
        selectedYear=year,
        monthlyRevenue=monthly_revenue,
        annualRevenue=annual_revenue,
        highestMonth=highest_month_name,
        highestRevenue=highest_revenue,
        monthNames=month_names
    )



@app.route("/reservations", methods=["GET"])
def reservations():
    conn = get_db_connection()
    cursor = conn.cursor()

    # Get user inputs
    selected_date = request.args.get("date", "")
    first_name = request.args.get("firstName", "").strip()
    last_name = request.args.get("lastName", "").strip()
    event_id = request.args.get("eventId", 1, type=int)
    start_date = request.args.get("startDate", "2025-06-01")
    end_date = request.args.get("endDate", "2025-06-05")

    # Get events for dropdown
    cursor.execute("""
        SELECT eventId, eventName
        FROM event
        ORDER BY eventId
    """)

    events = cursor.fetchall()

   
    # Query 2: Assigned bedrooms and customer charges
    cursor.execute("""
        SELECT room.roomName,
            customer.firstName,
            customer.lastName,
            reservation.reservationId,
            DATE(room_assignment.startDateTime) AS startDate,
            DATE(room_assignment.endDateTime) AS endDate,
            transaction_usage.transactionCharge
        FROM room
        JOIN room_assignment
            ON room.roomId = room_assignment.roomId
        JOIN reservation
            ON room_assignment.reservationId = reservation.reservationId
        JOIN billing_party
            ON reservation.billingPartyId = billing_party.billingPartyId
        JOIN customer
            ON billing_party.customerId = customer.customerId
        JOIN transaction_usage
            ON room_assignment.assignmentId = transaction_usage.assignmentId
        WHERE (:firstName = '' OR customer.firstName LIKE :firstNameSearch)
        AND (:lastName = '' OR customer.lastName LIKE :lastNameSearch)
        AND transaction_usage.serviceRateId IS NULL
        AND room.roomTypeId IN (1, 3)
        ORDER BY room_assignment.startDateTime ASC
    """, {
        "firstName": first_name,
        "lastName": last_name,
        "firstNameSearch": "%" + first_name + "%",
        "lastNameSearch": "%" + last_name + "%"
    })

    assigned_bedrooms = cursor.fetchall()


    # Query 4: Rooms booked for an event
    cursor.execute("""
        SELECT room.roomId,
               room.roomName,
               room.seatingCapacity
        FROM event
        JOIN event_room_assignment
            ON event.eventId = event_room_assignment.eventId
        JOIN room_assignment
            ON event_room_assignment.assignmentId = room_assignment.assignmentId
        JOIN room
            ON room_assignment.roomId = room.roomId
        WHERE event.eventId = :eventId
        ORDER BY room.seatingCapacity ASC
    """, {"eventId": event_id})

    event_rooms = cursor.fetchall()


    # Query 8: Overlapping room assignments
    cursor.execute("""
        SELECT room_assignment.roomId,
               room_assignment.reservationId,
               room_assignment.startDateTime,
               room_assignment.endDateTime,
               reservation.reservationStatus
        FROM room_assignment
        JOIN reservation
            ON room_assignment.reservationId = reservation.reservationId
        WHERE room_assignment.startDateTime < :endDate
        AND room_assignment.endDateTime > :startDate
        ORDER BY room_assignment.roomId
    """, {
        "startDate": start_date + " 00:00:00",
        "endDate": end_date + " 00:00:00"
    })

    room_schedule = cursor.fetchall()

    conn.close()

    return render_template(
        "reservations.html",
        events=events,
        selectedDate=selected_date,
        firstName=first_name,
        lastName=last_name,
        selectedEvent=event_id,
        startDate=start_date,
        endDate=end_date,
        assignedBedrooms=assigned_bedrooms,
        eventRooms=event_rooms,
        roomSchedule=room_schedule
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=True)

