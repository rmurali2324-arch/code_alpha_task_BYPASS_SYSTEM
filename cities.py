"""
INDIA_CITIES -- a broad list of major Indian cities across every state and
union territory, used to power the searchable From/To autocomplete fields.
"""

INDIA_CITIES = sorted(set([
    # Tamil Nadu
    "Chennai", "Madurai", "Coimbatore", "Tiruchirappalli", "Salem", "Tirunelveli",
    "Erode", "Vellore", "Thanjavur", "Tiruppur", "Hosur", "Karur", "Kanyakumari",
    "Dindigul", "Nagercoil", "Thoothukudi", "Kanchipuram", "Cuddalore", "Sivakasi",
    "Ooty", "Kumbakonam", "Rajapalayam", "Pollachi", "Namakkal", "Krishnagiri",

    # Karnataka
    "Bangalore", "Mysore", "Hubli", "Mangalore", "Belgaum", "Davanagere",
    "Bellary", "Shimoga", "Tumkur", "Udupi", "Hassan", "Gulbarga", "Bijapur",
    "Chikmagalur", "Coorg", "Bidar", "Mandya", "Raichur",

    # Kerala
    "Kochi", "Trivandrum", "Kozhikode", "Thrissur", "Kollam", "Kannur",
    "Alappuzha", "Palakkad", "Kottayam", "Malappuram", "Munnar", "Wayanad",
    "Idukki", "Kasaragod",

    # Andhra Pradesh
    "Visakhapatnam", "Vijayawada", "Guntur", "Nellore", "Kurnool", "Tirupati",
    "Rajahmundry", "Kadapa", "Kakinada", "Anantapur", "Chittoor", "Eluru",

    # Telangana
    "Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam", "Ramagundam",
    "Mahbubnagar", "Adilabad",

    # Maharashtra
    "Mumbai", "Pune", "Nagpur", "Nashik", "Aurangabad", "Solapur", "Kolhapur",
    "Amravati", "Thane", "Navi Mumbai", "Satara", "Sangli", "Akola", "Latur",
    "Ahmednagar", "Jalgaon", "Nanded", "Ratnagiri", "Mahabaleshwar", "Lonavala",

    # Delhi & NCR
    "New Delhi", "Delhi", "Gurugram", "Noida", "Faridabad", "Ghaziabad",

    # Gujarat
    "Ahmedabad", "Surat", "Vadodara", "Rajkot", "Bhavnagar", "Jamnagar",
    "Gandhinagar", "Junagadh", "Anand", "Nadiad", "Mehsana", "Bharuch", "Dwarka",

    # Punjab
    "Amritsar", "Ludhiana", "Jalandhar", "Patiala", "Bathinda", "Mohali",
    "Pathankot", "Hoshiarpur", "Moga",

    # Rajasthan
    "Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer", "Bikaner", "Alwar",
    "Bhilwara", "Sikar", "Pushkar", "Mount Abu", "Jaisalmer",

    # Odisha
    "Bhubaneswar", "Cuttack", "Rourkela", "Berhampur", "Sambalpur", "Puri",

    # West Bengal
    "Kolkata", "Howrah", "Durgapur", "Asansol", "Siliguri", "Darjeeling",
    "Kharagpur", "Malda",

    # Assam
    "Guwahati", "Dibrugarh", "Silchar", "Jorhat", "Tezpur", "Nagaon",

    # Bihar
    "Patna", "Gaya", "Bhagalpur", "Muzaffarpur", "Darbhanga", "Purnia",

    # Jharkhand
    "Ranchi", "Jamshedpur", "Dhanbad", "Bokaro", "Hazaribagh", "Deoghar",

    # Uttar Pradesh
    "Lucknow", "Kanpur", "Agra", "Varanasi", "Prayagraj", "Ghaziabad",
    "Meerut", "Noida", "Bareilly", "Aligarh", "Moradabad", "Gorakhpur",
    "Jhansi", "Mathura", "Ayodhya", "Firozabad", "Saharanpur",

    # Madhya Pradesh
    "Bhopal", "Indore", "Gwalior", "Jabalpur", "Ujjain", "Sagar", "Rewa",
    "Satna", "Khajuraho", "Dewas",

    # Chhattisgarh
    "Raipur", "Bhilai", "Bilaspur", "Korba", "Durg", "Jagdalpur",

    # Haryana
    "Chandigarh", "Panipat", "Ambala", "Hisar", "Karnal", "Rohtak", "Rewari",
    "Sonipat", "Yamunanagar",

    # Himachal Pradesh
    "Shimla", "Manali", "Dharamshala", "Kullu", "Solan", "Kasauli", "Dalhousie",

    # Goa
    "Panaji", "Margao", "Vasco da Gama", "Mapusa", "Calangute",

    # Jammu & Kashmir
    "Srinagar", "Jammu", "Anantnag", "Baramulla", "Gulmarg", "Pahalgam",

    # Ladakh
    "Leh", "Kargil",

    # Uttarakhand
    "Dehradun", "Haridwar", "Nainital", "Rishikesh", "Mussoorie", "Roorkee",
    "Haldwani",

    # Sikkim
    "Gangtok", "Namchi", "Pelling",

    # Nagaland
    "Kohima", "Dimapur",

    # Mizoram
    "Aizawl", "Lunglei",

    # Tripura
    "Agartala", "Udaipur (Tripura)",

    # Meghalaya
    "Shillong", "Tura",

    # Arunachal Pradesh
    "Itanagar", "Tawang",

    # Manipur
    "Imphal",

    # Andaman & Nicobar
    "Port Blair",

    # Lakshadweep
    "Kavaratti",

    # Puducherry
    "Puducherry", "Karaikal",

    # Daman & Diu
    "Daman", "Diu",

    # Chandigarh already listed above
]))
