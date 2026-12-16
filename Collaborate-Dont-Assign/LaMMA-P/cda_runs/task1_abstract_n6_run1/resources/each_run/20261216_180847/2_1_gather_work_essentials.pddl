(define (problem gather_work_essentials)
  (:domain robot6)
  (:objects
    robot6 - robot
    laptop - object
    bedroom - object
    living-room - object
  )
  (:init
    (at robot6 bedroom)
    (at-location laptop bedroom)
    (not (holding robot6 laptop))
    (not (inaction robot6))
  )
  (:goal
    (and
      (at-location laptop living-room)
    )
  )
)