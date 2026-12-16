(define (problem secure_furniture_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    couch - object
    dining_table - object
    living_room - object
  )
  (:init
    (at robot2 living_room)
    (inaction robot2)
  )
  (:goal
    (and
      (stable-positioned-furniture)
    )
  )
)